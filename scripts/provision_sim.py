"""Prepare the dev inventory layer and optionally issue simulator certificates."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import tempfile
import zipfile

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from simulator.identities import ACCOUNT_ID, inventory, load_json

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
REGION = "ap-southeast-2"
FIELDS = {"device_id", "thing_name", "client_id", "env", "source", "run_id"}
SIM_ID = re.compile(r"sim-[a-z0-9][a-z0-9-]{0,29}-[0-9]{3}")


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def prepare_inventory(base_path: Path, cohort_path: Path, output: Path) -> dict:
    base, cohort = inventory(base_path), inventory(cohort_path)
    if not 1 <= len(cohort) <= 100:
        raise ValueError("Select at most 100 simulator identities per batch")
    for entry in (*base.values(), *cohort.values()):
        if set(entry) != FIELDS or not isinstance(entry["run_id"], str) or not entry["run_id"]:
            raise ValueError("Inventory requires only the six reviewed fields, with a nonempty run_id")
    for device_id, entry in cohort.items():
        if entry["source"] != "simulated" or not SIM_ID.fullmatch(device_id):
            raise ValueError(f"Expected a new sim-<cohort>-NNN identity, got {device_id}")
        if device_id in base and base[device_id] != entry:
            raise ValueError(f"Cohort would overwrite a deployed inventory entry: {device_id}")

    # Terraform, Lambda và runner cùng đọc một bản inventory.
    document = {"schema_version": 1, "devices": list((base | cohort).values())}
    body = (json.dumps(document, indent=2) + "\n").encode()
    atomic_write(output / "inventory-dev.json", body)
    with tempfile.SpooledTemporaryFile() as archive_file:
        with zipfile.ZipFile(archive_file, "w") as archive:
            # Tên và timestamp cố định giữ hash ZIP ổn định khi nội dung không đổi.
            archive.writestr(zipfile.ZipInfo("inventory.json"), body)
        archive_file.seek(0)
        atomic_write(output / "inventory-layer.zip", archive_file.read())
    return cohort


def make_csr(device_id: str, key: Path, csr: Path, openssl: str) -> None:
    if not key.exists():
        # Private key sinh tại máy C; API AWS chỉ nhận CSR.
        with tempfile.TemporaryDirectory(dir=key.parent) as work:
            temp_key = Path(work) / "key.pem"
            subprocess.run(
                [openssl, "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                 "-out", str(temp_key)],
                check=True, capture_output=True,
            )
            atomic_write(key, temp_key.read_bytes())
    result = subprocess.run(
        [openssl, "req", "-new", "-key", str(key), "-subj", f"/CN={device_id}"],
        check=True, capture_output=True,
    )
    atomic_write(csr, result.stdout)


def certificate_id(cert: Path, key: Path, ca: Path) -> str:
    context = ssl.create_default_context(cafile=str(ca))
    context.load_cert_chain(str(cert), str(key), password=lambda: "")
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text("ascii").strip())).hexdigest()


def issue_batch(cohort: dict, private: Path, terraform_certs: Path, account: str, profile: str | None) -> None:
    openssl = shutil.which("openssl")
    if not openssl:
        raise ValueError("OpenSSL is required on PATH")
    ca = private / "root-ca.pem"
    ssl.create_default_context(cafile=str(ca))
    session = boto3.Session(profile_name=profile, region_name=REGION)
    if session.client("sts").get_caller_identity()["Account"] != account:
        raise ValueError("The signed-in AWS account does not match the approved dev account")
    # AWS tạo thêm cert nếu nhận lại cùng CSR. Không tự lặp lại request cấp cert.
    iot = session.client("iot", config=Config(retries={"total_max_attempts": 1}))
    registry_path = private / "provisioned.json"
    registry = load_json(registry_path) if registry_path.is_file() else {
        "account_id": account, "region": REGION, "devices": {},
    }
    if registry.get("account_id") != account or registry.get("region") != REGION:
        raise ValueError("Existing provisioned.json belongs to another account or region")
    devices = registry.get("devices")
    if not isinstance(devices, dict):
        raise ValueError("Invalid devices map in provisioned.json")

    # Kiểm các hồ sơ đã có trước khi cấp cert mới để tránh ghi đè identity cũ.
    known = set()
    for device_id, record in devices.items():
        fingerprint = record.get("certificate_id") if isinstance(record, dict) else None
        if not isinstance(fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            raise ValueError(f"Invalid certificate ID in registry for {device_id}")
        if fingerprint in known:
            raise ValueError("Duplicate certificate in existing registry")
        known.add(fingerprint)
    for device_id in cohort:
        device = private / device_id
        cert = device / "device-cert.pem"
        key = device / "private-key.pem"
        tf_cert = terraform_certs / device_id / "device_cert.crt"
        if (device / "issue.pending").exists() and not cert.is_file():
            raise ValueError(f"{device_id}: unresolved issuance. Reconcile on AWS before retrying")
        if device_id in devices and not (cert.is_file() and key.is_file()):
            raise ValueError(f"{device_id}: restore the existing cert/key")
        if tf_cert.exists() and (not cert.is_file() or tf_cert.read_bytes() != cert.read_bytes()):
            raise ValueError(f"{device_id}: Terraform certificate differs from the runner certificate")
        if cert.exists():
            fingerprint = certificate_id(cert, key, ca)
            record = devices.get(device_id)
            if record is None and not (device / "issue.pending").exists():
                raise ValueError(f"{device_id}: existing certificate needs its provisioning record")
            if record is not None and fingerprint != record["certificate_id"]:
                raise ValueError(f"{device_id}: certificate does not match the registry")
            if record is None and fingerprint in known:
                raise ValueError(f"{device_id}: certificate is assigned to another identity")
            if record is None:
                known.add(fingerprint)
            cloud = iot.describe_certificate(certificateId=fingerprint)["certificateDescription"]
            if cloud["status"] != "ACTIVE":
                raise ValueError(f"{device_id}: certificate is not ACTIVE on AWS")

    for device_id in cohort:
        device = private / device_id
        device.mkdir(parents=True, exist_ok=True)
        cert = device / "device-cert.pem"
        key = device / "private-key.pem"
        csr = device / "request.csr"
        pending = device / "issue.pending"
        if not cert.exists():
            make_csr(device_id, key, csr, openssl)
            # File tạo độc quyền cũng chặn hai lần chạy cấp cert trùng một ID.
            with pending.open("x", encoding="ascii") as marker:
                marker.write(f"{account}:{REGION}:{device_id}\n")
                marker.flush()
                os.fsync(marker.fileno())
            result = iot.create_certificate_from_csr(
                certificateSigningRequest=csr.read_text("ascii"), setAsActive=True
            )
            body = result["certificatePem"].encode("ascii")
            atomic_write(cert, body)
            fingerprint = certificate_id(cert, key, ca)
            if fingerprint != result["certificateId"] or fingerprint in known:
                raise ValueError(f"{device_id}: AWS returned an unexpected certificate")
            known.add(fingerprint)
        else:
            fingerprint = certificate_id(cert, key, ca)

        public_copy = terraform_certs / device_id / "device_cert.crt"
        atomic_write(public_copy, cert.read_bytes())
        devices.setdefault(device_id, {"certificate_id": fingerprint, "first_seq": "0"})
        atomic_write(registry_path, (json.dumps(registry, indent=2) + "\n").encode())
        pending.unlink(missing_ok=True)
        print(f"{device_id}: certificate ready for Terraform attachment")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-inventory", required=True, type=Path)
    parser.add_argument("--cohort", type=Path, default=Path("simulator/inventories/cohort-100.json"))
    parser.add_argument("--issue-certificates", action="store_true")
    parser.add_argument("--account-id")
    parser.add_argument("--profile")
    parser.add_argument("--confirm-new-sequences", action="store_true",
                        help="Confirm first_seq=0 is safe for new entries; existing records are retained")
    args = parser.parse_args()
    if args.issue_certificates and (
        not args.confirm_new_sequences or not ACCOUNT_ID.fullmatch(args.account_id or "")
    ):
        parser.error("Issuance requires --account-id and --confirm-new-sequences")

    output = LOCAL / "simulator/provisioning"
    private = LOCAL / "simulator/private-dev"
    terraform_certs = LOCAL / "certs"
    try:
        # Tránh ghi một key qua symlink ra ngoài thư mục local đã chọn.
        for directory in (output, private, terraform_certs):
            if not directory.resolve().is_relative_to(LOCAL.resolve()):
                raise ValueError(f"Directory must resolve under .local: {directory}")
        output.mkdir(parents=True, exist_ok=True)
        lock = output / "provision.lock"
        with lock.open("x", encoding="ascii") as marker:
            marker.write(str(os.getpid()))
        try:
            cohort = prepare_inventory(args.base_inventory, args.cohort, output)
            print(f"Prepared inventory and layer for {len(cohort)} simulator devices in {output}")
            if args.issue_certificates:
                for device_id in cohort:
                    for parent in (private, terraform_certs):
                        path = parent / device_id
                        if path.resolve() != parent.resolve() / device_id:
                            raise ValueError(f"Device directory must not be redirected: {device_id}")
                issue_batch(cohort, private, terraform_certs, args.account_id, args.profile)
            else:
                print("Plan only: no AWS API calls.")
        finally:
            lock.unlink(missing_ok=True)
    except (OSError, ValueError, subprocess.CalledProcessError, BotoCoreError, ClientError) as error:
        parser.exit(2, f"Provisioning stopped: {error}\n")


if __name__ == "__main__":
    main()
