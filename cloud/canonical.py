import hashlib
import json
from decimal import Decimal

FIELDS = (
    "seq",
    "sample_ts",
    "clock_quality",
    "status",
    "temperature_c",
    "humidity_pct",
)


def canonical_sample_bytes(device_id: str, sample: dict) -> bytes:
    values = {key: sample[key] for key in FIELDS}
    for key in ("temperature_c", "humidity_pct"):
        if values[key] is not None:
            number = Decimal(str(values[key])).normalize()
            values[key] = "0" if number == 0 else format(number, "f")

    values["device_id"] = device_id
    return json.dumps(
        values, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


def compute_sample_hash(device_id: str, sample: dict) -> str:
    """Return 64-character hex SHA-256 digest of canonical sample bytes."""
    return hashlib.sha256(canonical_sample_bytes(device_id, sample)).hexdigest()
