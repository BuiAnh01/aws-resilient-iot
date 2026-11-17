import hashlib
import json
from decimal import Decimal
from typing import Any, Dict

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
            values[key] = "0" if number == 0 else format(number.normalize(), "f")
    
    values["device_id"] = device_id
    return json.dumps(
        values, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


def compute_sample_hash(device_id: str, sample: Dict[str, Any]) -> str:
    """Trả về chuỗi mã băm SHA-256 hex 64 ký tự của sample đã chuẩn hóa."""
    return hashlib.sha256(canonical_sample_bytes(device_id, sample)).hexdigest()
