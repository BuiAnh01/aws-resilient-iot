"""Compile/run production firmware logic on the host; no serial port or AWS needed."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

class FirmwareDeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("gcc")
        if not compiler:
            raise RuntimeError("Install a C compiler (gcc) and put it in PATH to run firmware host tests")
        cls.directory = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.directory.name) / "test_delivery.exe"
        compiled = subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-g",
            "-I"+str(ROOT/"tests/firmware/support"), "-I"+str(ROOT/"firmware/main"),
            "-I"+str(ROOT/"firmware"), str(ROOT/"tests/firmware/test_delivery.c"),
            *[str(ROOT/"firmware/main"/name) for name in ["queue.c","telemetry.c","delivery.c"]],
            "-o", str(cls.binary)], capture_output=True, text=True)
        if compiled.returncode:
            cls.directory.cleanup()
            raise RuntimeError(compiled.stdout + compiled.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_queue_ack_retry_deadline(self):
        result = subprocess.run([str(self.binary)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn("PASS:", result.stdout)

    def test_encoded_payload_passes_validator(self):
        from cloud.validation import validate_body
        result = subprocess.run([str(self.binary), "emit"], check=True, capture_output=True, text=True)
        raw = result.stdout.strip()
        payload = json.loads(raw)
        self.assertLess(len(raw.encode()), 2048)
        self.assertEqual(payload["samples"][-1]["seq"], str(2**64-1))
        self.assertIsNone(payload["samples"][1]["temperature_c"])
        self.assertIsNone(payload["samples"][1]["sample_ts"])
        self.assertEqual(payload["samples"][0]["temperature_c"], -12.345)
        envelope = json.dumps(dict(payload_b64=base64.b64encode(raw.encode()).decode(),
            client_id="esp32-01", topic="cc/dev/esp32-01/telemetry", rule_received_ms=1794873600000))
        devices = {"esp32-01": {"env":"dev", "client_id":"esp32-01", "source":"real"}}
        validated, _, _ = validate_body(envelope, devices, "dev")
        self.assertEqual(validated, payload)

if __name__ == "__main__":
    unittest.main()
