import base64
import binascii
from datetime import datetime, UTC
import json
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker

UINT64_MAX = 2**64 - 1
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "contracts" / "telemetry-v1.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text("utf-8"))
# The schema also enforces OK/READ_ERROR value nulls, SYNCED/UNSYNCED sample_ts and value ranges.
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


class InvalidMessage(ValueError):
    pass


def _reject_duplicate(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidMessage(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(_val):
    raise InvalidMessage("NaN or Infinity in JSON")


def strict_json_loads(text: str) -> dict:
    try:
        val = json.loads(
            text,
            object_pairs_hook=_reject_duplicate,
            parse_constant=_reject_constant,
        )
    except (ValueError, TypeError):
        raise InvalidMessage("Invalid JSON format")
    if not isinstance(val, dict):
        raise InvalidMessage("Expected JSON object as root element")
    return val


def parse_utc_timestamp(value: str) -> datetime:
    # jsonschema checks "format: date-time" only when rfc3339-validator is installed, so check here.
    if not isinstance(value, str) or not value.endswith("Z"):
        raise InvalidMessage("UTC timestamp must be a string ending with Z")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise InvalidMessage("Invalid date-time format")
    if parsed.utcoffset() != UTC.utcoffset(parsed):
        raise InvalidMessage("Timestamp timezone must be UTC")
    return parsed


def load_inventory_devices(document: dict, env: str) -> dict:
    if document.get("schema_version") != 1 or not isinstance(document.get("devices"), list):
        raise InvalidMessage("Schema_version must be 1 and devices must be list")
    result = {}
    for entry in document["devices"]:
        if not isinstance(entry, dict):
            raise InvalidMessage("Entry is not a dict")
        if entry.get("env") != env:
            raise InvalidMessage("Invalid Environment")
        if entry.get("source") not in {"real", "simulated"}:
            raise InvalidMessage("Invalid Source")
        if not (entry.get("device_id") == entry.get("thing_name") == entry.get("client_id")):
            raise InvalidMessage("Thing name, client ID, and device ID must agree")
        if entry["device_id"] in result:
            raise InvalidMessage(f"Duplicate inventory entry: {entry['device_id']}")
        result[entry["device_id"]] = entry
    return result


def validate_body(body: str, devices: dict, env: str) -> tuple[dict, dict, str]:
    """Validate one SQS body from the IoT Rule. Returns (payload, inventory entry, received UTC)."""
    if not isinstance(body, str) or len(body.encode("utf-8")) > 16384:
        raise InvalidMessage("Oversized SQS message body (> 16 KiB)")
    envelope = strict_json_loads(body)
    expected_keys = {"payload_b64", "client_id", "topic", "rule_received_ms"}
    if set(envelope) != expected_keys:
        raise InvalidMessage(f"Unexpected rule envelope structure. Expected: {expected_keys}")

    try:
        wire = base64.b64decode(envelope["payload_b64"], validate=True)
        if len(wire) >= 2048:
            raise InvalidMessage("Raw telemetry payload must be strictly < 2048 bytes")
        payload = strict_json_loads(wire.decode("utf-8"))
    except (ValueError, TypeError, UnicodeError, binascii.Error) as exc:
        raise InvalidMessage("Invalid base64 payload encoding") from exc

    if next(VALIDATOR.iter_errors(payload), None) is not None:
        raise InvalidMessage("Payload violates telemetry-v1 schema contract")

    # Trust the device only through the inventory: client ID and topic must match it.
    device_id = payload["device_id"]
    entry = devices.get(device_id)
    if entry is None:
        raise InvalidMessage(f"Unprovisioned device: {device_id}")
    if envelope["client_id"] != entry["client_id"]:
        raise InvalidMessage("Trusted client_id does not match device inventory")
    expected_topic = f"cc/{env}/{device_id}/telemetry"
    if envelope["topic"] != expected_topic:
        raise InvalidMessage(f"Topic mismatch: got {envelope['topic']}, expected {expected_topic}")
    if (entry["source"] == "simulated") != (payload["power_profile"] == "simulated"):
        raise InvalidMessage("Power profile disagrees with trusted inventory source")

    received_ms = envelope["rule_received_ms"]
    if not isinstance(received_ms, int) or received_ms < 0:
        raise InvalidMessage("Invalid rule_received_ms timestamp")
    received_utc = datetime.fromtimestamp(received_ms / 1000, UTC).isoformat().replace("+00:00", "Z")

    if payload["publish_ts"] is not None:
        parse_utc_timestamp(payload["publish_ts"])

    seen = set()
    for sample in payload["samples"]:
        seq = int(sample["seq"])
        if seq > UINT64_MAX:  # the schema pattern allows up to 20 digits
            raise InvalidMessage("Sequence number exceeds uint64 max")
        if seq in seen:
            raise InvalidMessage(f"Duplicate sequence number within packet: {seq}")
        seen.add(seq)
        if sample["sample_ts"] is not None:
            parse_utc_timestamp(sample["sample_ts"])

    return payload, entry, received_utc
