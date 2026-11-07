import base64
import binascii
from datetime import datetime, UTC
import json
import math
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker

UINT64_MAX = 2**64 - 1
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "contracts" / "telemetry-v1.schema.json"
if not SCHEMA_PATH.exists():
    SCHEMA_PATH = Path(__file__).resolve().parent / "contracts" / "telemetry-v1.schema.json"

SCHEMA = json.loads(SCHEMA_PATH.read_text("utf-8"))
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
    raise InvalidMessage("Non-infinite JSON number (NaN/Infinite) detected")


def strict_json_loads(text: str) -> dict:
    try:
        val = json.loads(
            text,
            object_pairs_hook=_reject_duplicate,
            parse_constant=_reject_constant,
        )
    except (ValueError, TypeError) as exc:
        raise InvalidMessage("Invalid JSON format")
    if not isinstance(val, dict):
        raise InvalidMessage("Expected JSON object as root element")
    return val


def parse_utc_timestamp(value: str) -> datetime:
    # Check neu value la dinh dang str va ket thuc bang "Z"
    if not isinstance(value, str) or not value.endswith("Z"):
        raise InvalidMessage("UTC timestamp must be a string or end with Z")
    try:
        parse = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidMessage("Invalid date-time format")
    if parse.utcoffset() != UTC.utcoffset(parse):
        raise InvalidMessage("Timestamp timezone must be UTC (00:00)")
    return parse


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
    # ── Chốt 1: Check vỏ phong bì SQS Envelope & Kích thước (< 16 KiB) ──
    if not isinstance(body, str) or len(body.encode("utf-8")) > 16384:
        raise InvalidMessage("Oversized SQS message body (> 16 KiB)")
    envelope = strict_json_loads(body)
    expected_envelop_keys = {"payload_b64", "client_id", "topic", "rule_received_ms"}
    if set(envelope.keys()) != expected_envelop_keys:
        raise InvalidMessage(f"Unexpected rule envelope structure. Expected: {expected_envelop_keys}")

    # ── Chốt 2: Bóc base64 & check kích thước payload thô (< 2048 bytes) ──
    try:
        wire = base64.b64decode(envelope["payload_b64"], validate=True)
        if len(wire) >= 2048:
            raise InvalidMessage("Raw telemetry payload must be strictly < 2048 bytes")
        payload = strict_json_loads(wire.decode("utf-8"))
    except (ValueError, TypeError, UnicodeError, binascii.Error) as exc:
        raise InvalidMessage("Invalid base64 payload encoding") from exc

    if next(VALIDATOR.iter_errors(payload), None) is not None:
        raise InvalidMessage("Payload violates telemetry-v1 schema contract")

    device_id = payload["device_id"]
    entry = devices.get(device_id)
    if entry is None or entry.get("env") != env:
        raise InvalidMessage(f"Unprovisioned or environment mismatched device: {device_id}")
    
    if envelope["client_id"] != entry["client_id"]:
        raise InvalidMessage("Trusted client_id does not match device inventory")
    
    # Khớp topic: cc/{env}/{device_id}/telemetry
    expected_topic = f"cc/{env}/{device_id}/telemetry"
    if envelope["topic"] != expected_topic:
        raise InvalidMessage(f"Topic mismatch: got {envelope['topic']}, expected {expected_topic}")
    
    if (entry.get("source") == "simulated") != (payload["power_profile"] == "simulated"):
        raise InvalidMessage("Power profile disagrees with trusted inventory source")

    received_ms = envelope["rule_received_ms"]
    if not isinstance(received_ms, int) or received_ms < 0:
        raise InvalidMessage("Invalid rule_received_ms timestamp")
    received_utc = datetime.fromtimestamp(received_ms / 1000, UTC).isoformat().replace("+00:00", "Z")

    # 5.2 Kiểm tra giờ publish
    if payload["publish_ts"] is not None:
        parse_utc_timestamp(payload["publish_ts"])

    # 5.3 Duyệt từng mẫu đo trong gói tin
    seen_sequences = set()
    for sample in payload["samples"]:
        # Chuyển chuỗi "seq" thành số nguyên và check không vượt trần uint64
        seq = int(sample["seq"])
        if seq > UINT64_MAX:
            raise InvalidMessage("Sequence number exceeds uint64 max")
        if seq in seen_sequences:
            raise InvalidMessage(f"Duplicate sequence number within packet: {seq}")
        seen_sequences.add(seq)

        # Kiểm tra sample_ts nếu có
        if sample["sample_ts"] is not None:
            parse_utc_timestamp(sample["sample_ts"])

        # Đảm bảo nhiệt độ và độ ẩm là số thực hữu hạn (không bị NaN hay Infinity)
        for field in ("temperature_c", "humidity_pct"):
            val = sample[field]
            if val is not None and not math.isfinite(val):
                raise InvalidMessage(f"Measurement {field} is not a finite number")

    return payload, entry, received_utc
