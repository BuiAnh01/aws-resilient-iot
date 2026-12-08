import hashlib
import re
import ssl
from dataclasses import dataclass
from pathlib import Path

from cloud.validation import load_inventory_devices, strict_json_loads

DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
ACCOUNT_ID = re.compile(r"[0-9]{12}")


@dataclass(frozen=True)
class Identity:
    device_id: str
    first_seq: int = 0
    context: ssl.SSLContext | None = None

    @property
    def topic(self) -> str:
        return f"cc/dev/{self.device_id}/telemetry"


def load_json(path: Path) -> dict:
    return strict_json_loads(path.read_text(encoding="utf-8"))


def inventory(path: Path) -> dict:
    entries = load_inventory_devices(load_json(path), "dev")
    for device_id in entries:
        if not isinstance(device_id, str) or not DEVICE_ID.fullmatch(device_id):
            raise ValueError("Invalid inventory device ID")
    return entries


def plan_inventory(cohort: str, count: int) -> dict:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,29}", cohort):
        raise ValueError("Cohort must contain 1–30 lowercase letters/digits/hyphens")
    return {
        "schema_version": 1,
        "devices": [
            {
                "device_id": device_id,
                "thing_name": device_id,
                "client_id": device_id,
                "env": "dev",
                "source": "simulated",
                "run_id": cohort,
            }
            for device_id in (f"sim-{cohort}-{number:03d}" for number in range(1, count + 1))
        ],
    }


def load_identities(
    cohort: dict,
    approved: dict,
    private_dir: Path,
    account_id: str,
    region: str,
) -> list[Identity]:
    registry = load_json(private_dir / "provisioned.json")
    if registry.get("account_id") != account_id or registry.get("region") != region:
        raise ValueError("Provisioned account/region does not match the approved limits")
    devices = registry.get("devices")
    if not isinstance(devices, dict):
        raise ValueError("Provisioned registry needs a devices object")

    result = []
    seen_fingerprints = set()
    for device_id, entry in cohort.items():
        if approved.get(device_id) != entry:
            raise ValueError(f"Approved dev inventory is missing or mismatches {device_id}")
        record = devices.get(device_id)
        if not isinstance(record, dict):
            raise ValueError(f"No provisioning record for {device_id}")
        first_seq = record.get("first_seq")
        if type(first_seq) is not str or not re.fullmatch(r"0|[1-9][0-9]{0,19}", first_seq):
            raise ValueError(f"Invalid first_seq for {device_id}")
        if int(first_seq) >= 1 << 64:
            raise ValueError(f"first_seq exceeds uint64 for {device_id}")

        cert = private_dir / device_id / "device-cert.pem"
        key = private_dir / device_id / "private-key.pem"
        fingerprint = hashlib.sha256(
            ssl.PEM_cert_to_DER_cert(cert.read_text(encoding="ascii").strip())
        ).hexdigest()
        if fingerprint != record.get("certificate_id") or fingerprint in seen_fingerprints:
            raise ValueError(f"Mismatched or reused certificate for {device_id}")
        seen_fingerprints.add(fingerprint)

        # Kiểm tra CA, tên máy chủ và cặp cert/key trước khi mở kết nối.
        context = ssl.create_default_context(cafile=str(private_dir / "root-ca.pem"))
        context.load_cert_chain(str(cert), str(key), password=lambda: "")
        result.append(Identity(device_id, int(first_seq), context))
    return result
