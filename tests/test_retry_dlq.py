import base64
from datetime import datetime, timezone
import json
import unittest
from cloud.consumer import process_event
from cloud.storage import MemoryStore


def _encode_b64(obj: dict) -> str:
    return base64.b64encode(json.dumps(obj).encode("utf-8")).decode("utf-8")


class TestRetryAndBatchIsolation(unittest.TestCase):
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
        self.now = datetime(2026, 10, 25, 14, 0, 0, tzinfo=timezone.utc)
        self.emitted_logs = []

    def fake_emit(self, record):
        self.emitted_logs.append(record)

    def test_partial_batch_failure_isolation(self):
        # Good payload with valid schema and identity
        good_telemetry = {
            "schema_version": 1,
            "device_id": "esp32-01",
            "boot_id": "boot-1",
            "publish_ts": "2026-10-25T13:59:50Z",
            "power_profile": "simulated",
            "samples": [
                {
                    "seq": "10",
                    "sample_ts": "2026-10-25T13:59:40Z",
                    "clock_quality": "SYNCED",
                    "status": "OK",
                    "temperature_c": 26.5,
                    "humidity_pct": 58.0,
                }
            ],
        }
        good_envelope = {
            "client_id": "esp32-01",
            "topic": "cc/dev/esp32-01/telemetry",
            "rule_received_ms": 1792936790000,
            "payload_b64": _encode_b64(good_telemetry),
        }

        # Corrupted payload (invalid schema: missing 'boot_id' and invalid status)
        bad_telemetry = {
            "schema_version": 1,
            "device_id": "esp32-01",
            "publish_ts": "2026-10-25T13:59:51Z",
            "power_profile": "simulated",
            "samples": [
                {
                    "seq": "11",
                    "sample_ts": "2026-10-25T13:59:45Z",
                    "clock_quality": "SYNCED",
                    "status": "CORRUPTED_STATUS",
                }
            ],
        }
        bad_envelope = {
            "client_id": "esp32-01",
            "topic": "cc/dev/esp32-01/telemetry",
            "rule_received_ms": 1792936791000,
            "payload_b64": _encode_b64(bad_telemetry),
        }

        # Another good payload arriving after the corrupted one
        good_telemetry_2 = {
            "schema_version": 1,
            "device_id": "esp32-01",
            "boot_id": "boot-1",
            "publish_ts": "2026-10-25T13:59:52Z",
            "power_profile": "simulated",
            "samples": [
                {
                    "seq": "12",
                    "sample_ts": "2026-10-25T13:59:50Z",
                    "clock_quality": "SYNCED",
                    "status": "OK",
                    "temperature_c": 27.0,
                    "humidity_pct": 59.0,
                }
            ],
        }
        good_envelope_2 = {
            "client_id": "esp32-01",
            "topic": "cc/dev/esp32-01/telemetry",
            "rule_received_ms": 1792936792000,
            "payload_b64": _encode_b64(good_telemetry_2),
        }

        # Construct SQS batch with 3 records: [Good, Bad, Good]
        sqs_event = {
            "Records": [
                {"messageId": "msg-001", "body": json.dumps(good_envelope)},
                {"messageId": "msg-002", "body": json.dumps(bad_envelope)},
                {"messageId": "msg-003", "body": json.dumps(good_envelope_2)},
            ]
        }

        result = process_event(
            sqs_event,
            self.store,
            self.devices,
            self.env,
            clock=lambda: self.now,
            emit=self.fake_emit,
        )

        # 1. Verify batchItemFailures contains ONLY the failed record ID (msg-002)
        self.assertEqual(result, {"batchItemFailures": [{"itemIdentifier": "msg-002"}]})

        # 2. Verify both good records (msg-001 and msg-003) were committed successfully to the store
        self.assertIn(("dev#esp32-01", 10), self.store.rows)
        self.assertTrue(self.store.rows[("dev#esp32-01", 10)]["complete"])

        self.assertIn(("dev#esp32-01", 12), self.store.rows)
        self.assertTrue(self.store.rows[("dev#esp32-01", 12)]["complete"])

        # 3. Verify bad record (seq=11) was NOT written to the store
        self.assertNotIn(("dev#esp32-01", 11), self.store.rows)

        # 4. Verify structured logs reflect isolated statuses
        self.assertEqual(len(self.emitted_logs), 3)
        self.assertEqual(self.emitted_logs[0]["message_id"], "msg-001")
        self.assertEqual(self.emitted_logs[0]["status"], "COMPLETE")

        self.assertEqual(self.emitted_logs[1]["message_id"], "msg-002")
        self.assertEqual(self.emitted_logs[1]["status"], "RETRY")
        self.assertEqual(self.emitted_logs[1]["error"], "InvalidMessage")

        self.assertEqual(self.emitted_logs[2]["message_id"], "msg-003")
        self.assertEqual(self.emitted_logs[2]["status"], "COMPLETE")


if __name__ == "__main__":
    unittest.main()
