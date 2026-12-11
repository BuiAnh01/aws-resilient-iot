import base64
from datetime import datetime, timezone
import json
import unittest
from cloud.consumer import process_event
from cloud.storage import MemoryStore


def _encode_b64(obj: dict) -> str:
    return base64.b64encode(json.dumps(obj).encode("utf-8")).decode("utf-8")


class TestStructuredLogging(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.env = "dev"
        self.devices = {
            "esp32-01": {
                "device_id": "esp32-01",
                "client_id": "esp32-01",
                "env": "dev",
                "source": "simulated",
                "run_id": "run-01",
            }
        }
        self.now = datetime(2026, 10, 25, 15, 0, 0, tzinfo=timezone.utc)
        self.logged_lines = []

    def capture_emit(self, record):
        # Emits strictly single-line canonical JSON as in production Lambda
        self.logged_lines.append(json.dumps(record, separators=(",", ":")))

    def test_success_log_structure(self):
        telemetry = {
            "schema_version": 1,
            "device_id": "esp32-01",
            "boot_id": "boot-1",
            "publish_ts": "2026-10-25T14:59:50Z",
            "power_profile": "simulated",
            "samples": [
                {
                    "seq": "101",
                    "sample_ts": "2026-10-25T14:59:40Z",
                    "clock_quality": "SYNCED",
                    "status": "OK",
                    "temperature_c": 25.5,
                    "humidity_pct": 60.0,
                },
                {
                    "seq": "102",
                    "sample_ts": "2026-10-25T14:59:45Z",
                    "clock_quality": "SYNCED",
                    "status": "OK",
                    "temperature_c": 25.8,
                    "humidity_pct": 60.2,
                },
            ],
        }
        envelope = {
            "client_id": "esp32-01",
            "topic": "cc/dev/esp32-01/telemetry",
            "rule_received_ms": 1792940390000,
            "payload_b64": _encode_b64(telemetry),
        }
        event = {"Records": [{"messageId": "msg-success-123", "body": json.dumps(envelope)}]}

        process_event(
            event,
            self.store,
            self.devices,
            self.env,
            clock=lambda: self.now,
            emit=self.capture_emit,
        )

        self.assertEqual(len(self.logged_lines), 1)
        parsed = json.loads(self.logged_lines[0])

        # Validate required success log fields
        self.assertEqual(parsed["env"], "dev")
        self.assertEqual(parsed["run_id"], "run-01")
        self.assertEqual(parsed["device_id"], "esp32-01")
        self.assertEqual(parsed["seq"], ["101", "102"])
        self.assertEqual(parsed["message_id"], "msg-success-123")
        self.assertEqual(parsed["status"], "COMPLETE")
        self.assertIsNone(parsed["error"])

        # Security check: verify no credentials or raw base64 leaked in log line
        raw_text = self.logged_lines[0]
        self.assertNotIn("payload_b64", raw_text)
        self.assertNotIn("password", raw_text)
        self.assertNotIn("secret", raw_text)

    def test_failure_log_structure(self):
        # Envelope with unprovisioned device to trigger validation error
        corrupted_envelope = {
            "client_id": "esp32-unknown",
            "topic": "cc/dev/esp32-unknown/telemetry",
            "rule_received_ms": 1792940390000,
            "payload_b64": _encode_b64({"schema_version": 1, "device_id": "esp32-unknown"}),
        }
        event = {"Records": [{"messageId": "msg-error-456", "body": json.dumps(corrupted_envelope)}]}

        process_event(
            event,
            self.store,
            self.devices,
            self.env,
            clock=lambda: self.now,
            emit=self.capture_emit,
        )

        self.assertEqual(len(self.logged_lines), 1)
        parsed = json.loads(self.logged_lines[0])

        # Validate required failure log fields
        self.assertEqual(parsed["env"], "dev")
        self.assertEqual(parsed["message_id"], "msg-error-456")
        self.assertEqual(parsed["status"], "RETRY")
        self.assertEqual(parsed["error"], "InvalidMessage")


if __name__ == "__main__":
    unittest.main()
