"""Provision a simulator cohort: one AWS IoT certificate per device, plus the files Terraform and the runner read.

Usage: python scripts/provision_sim.py .local/simulator/handoff-dev/cohort-100.json

- Creates a certificate for each device that has none yet in .local/certs/<device_id>/ (Terraform layout).
- Copies cert/key into .local/simulator/private-dev/ (runner layout) and writes provisioned.json there.
- Adds missing devices to infra/inventory.json. Then run terraform apply to create the Things and policies.
Re-running is safe: existing certificates and inventory entries are kept.
"""
import hashlib
import json
import shutil
import ssl
import sys
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
CERTS = ROOT / ".local" / "certs"
PRIVATE = ROOT / ".local" / "simulator" / "private-dev"
INVENTORY = ROOT / "infra" / "inventory.json"
REGION = "ap-southeast-2"

cohort = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["devices"]
iot = boto3.client("iot", region_name=REGION)
account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]

PRIVATE.mkdir(parents=True, exist_ok=True)
shutil.copy(CERTS / "root_ca.pem", PRIVATE / "root-ca.pem")
registry_path = PRIVATE / "provisioned.json"
if registry_path.exists():
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
else:
    registry = {"account_id": account, "region": REGION, "devices": {}}

for device in cohort:
    name = device["device_id"]
    folder = CERTS / name
    if not (folder / "device_cert.crt").exists():
        created = iot.create_keys_and_certificate(setAsActive=True)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "device_cert.crt").write_text(created["certificatePem"], encoding="ascii")
        (folder / "private.key").write_text(created["keyPair"]["PrivateKey"], encoding="ascii")

    pem = (folder / "device_cert.crt").read_text(encoding="ascii")
    cert_id = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem.strip())).hexdigest()
    (PRIVATE / name).mkdir(exist_ok=True)
    shutil.copy(folder / "device_cert.crt", PRIVATE / name / "device-cert.pem")
    shutil.copy(folder / "private.key", PRIVATE / name / "private-key.pem")
    # first_seq "0" = brand-new identity; keep an existing value on re-runs.
    registry["devices"].setdefault(name, {"first_seq": "0"})["certificate_id"] = cert_id

registry_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")

inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
known = {d["device_id"] for d in inventory["devices"]}
inventory["devices"] += [d for d in cohort if d["device_id"] not in known]
INVENTORY.write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")

print(f"{len(cohort)} devices ready; inventory has {len(inventory['devices'])} devices")
