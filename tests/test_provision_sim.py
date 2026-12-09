import hashlib
import json
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from botocore.exceptions import EndpointConnectionError

from scripts.provision_sim import REGION, issue_batch, prepare_inventory
from simulator.identities import inventory, load_identities, plan_inventory

ACCOUNT = "123456789012"
ID = "sim-test-001"
OPENSSL = shutil.which("openssl")


class ProvisioningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.private = self.root / "private"
        self.private.mkdir()
        self.tf = self.root / "tf-certs"
        self.cohort = {entry["device_id"]: entry for entry in plan_inventory("test", 1)["devices"]}

    def test_layer_and_inventory_match_and_preserve_current_devices(self):
        base = self.root / "base.json"
        original = dict(next(iter(self.cohort.values())), device_id="esp32-01",
                        thing_name="esp32-01", client_id="esp32-01", source="real")
        base.write_text(json.dumps({"schema_version": 1, "devices": [original]}))
        cohort = self.root / "cohort.json"
        cohort.write_text(json.dumps(plan_inventory("test", 100)))
        output = self.root / "output"
        prepare_inventory(base, cohort, output)
        merged = output / "inventory-dev.json"
        self.assertEqual(len(inventory(merged)), 101)
        self.assertEqual(inventory(merged)["esp32-01"], original)
        layer = output / "inventory-layer.zip"
        before = layer.read_bytes()
        prepare_inventory(base, cohort, output)
        self.assertEqual(before, layer.read_bytes())
        with zipfile.ZipFile(layer) as archive:
            self.assertEqual(archive.namelist(), ["inventory.json"])
            self.assertEqual(archive.read("inventory.json"), merged.read_bytes())
        conflict = self.cohort[ID] | {"run_id": "previous-run"}
        base.write_text(json.dumps({"schema_version": 1, "devices": [conflict]}))
        with self.assertRaisesRegex(ValueError, "overwrite"):
            prepare_inventory(base, cohort, output)

    @unittest.skipUnless(OPENSSL, "OpenSSL is required for the CSR fixture")
    def test_issue_from_csr_and_resume_without_creating_a_second_certificate(self):
        ca = self.private / "root-ca.pem"
        ca_key = self.root / "test-ca.key"
        subprocess.run([OPENSSL, "req", "-x509", "-newkey", "ec", "-pkeyopt",
                        "ec_paramgen_curve:P-256", "-nodes", "-subj", "/CN=Local Test CA",
                        "-days", "1", "-keyout", str(ca_key), "-out", str(ca)],
                       check=True, capture_output=True)

        def sign(certificateSigningRequest, setAsActive):
            self.assertTrue(setAsActive)
            self.assertIn("BEGIN CERTIFICATE REQUEST", certificateSigningRequest)
            self.assertNotIn("PRIVATE KEY", certificateSigningRequest)
            issued = subprocess.run(
                [OPENSSL, "x509", "-req", "-CA", str(ca), "-CAkey", str(ca_key),
                 "-set_serial", "1", "-days", "1"],
                input=certificateSigningRequest.encode(), check=True, capture_output=True,
            ).stdout.decode("ascii")
            fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(issued)).hexdigest()
            return {"certificatePem": issued, "certificateId": fingerprint}

        with patch("scripts.provision_sim.boto3.Session") as session:
            iot = session.return_value.client.return_value
            iot.get_caller_identity.return_value = {"Account": ACCOUNT}
            iot.create_certificate_from_csr.side_effect = sign
            iot.describe_certificate.return_value = {"certificateDescription": {"status": "ACTIVE"}}
            issue_batch(self.cohort, self.private, self.tf, ACCOUNT, None)
            issue_batch(self.cohort, self.private, self.tf, ACCOUNT, None)
            self.assertEqual(iot.create_certificate_from_csr.call_count, 1)

        self.assertEqual(
            (self.tf / ID / "device_cert.crt").read_bytes(),
            (self.private / ID / "device-cert.pem").read_bytes(),
        )
        self.assertEqual(list((self.tf / ID).iterdir()), [self.tf / ID / "device_cert.crt"])
        identities = load_identities(self.cohort, self.cohort, self.private, ACCOUNT, REGION)
        self.assertEqual((identities[0].device_id, identities[0].first_seq), (ID, 0))

    def test_uncertain_aws_response_stops_instead_of_issuing_again(self):
        def local_csr(_device_id, _key, csr, _openssl):
            csr.write_text("test-csr")

        with (
            patch("scripts.provision_sim.shutil.which", return_value="openssl"),
            patch("scripts.provision_sim.ssl.create_default_context"),
            patch("scripts.provision_sim.make_csr", side_effect=local_csr),
            patch("scripts.provision_sim.boto3.Session") as session,
        ):
            iot = session.return_value.client.return_value
            iot.get_caller_identity.return_value = {"Account": ACCOUNT}
            iot.create_certificate_from_csr.side_effect = EndpointConnectionError(endpoint_url="mock")
            with self.assertRaises(EndpointConnectionError):
                issue_batch(self.cohort, self.private, self.tf, ACCOUNT, None)
            with self.assertRaisesRegex(ValueError, "unresolved issuance"):
                issue_batch(self.cohort, self.private, self.tf, ACCOUNT, None)
            self.assertEqual(iot.create_certificate_from_csr.call_count, 1)
