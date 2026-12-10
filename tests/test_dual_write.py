import unittest
from datetime import datetime, timezone
from copy import deepcopy
from cloud.storage import MemoryStore, make_row, persist


class FaultyMemoryStore(MemoryStore):
    """Extends MemoryStore to simulate network/service failures during S3 write."""

    def __init__(self, fail_on_s3_seq=None):
        super().__init__()
        self.fail_on_s3_seq = fail_on_s3_seq
        self.s3_failure_triggered = False

    def ensure_raw(self, row: dict) -> None:
        if self.fail_on_s3_seq is not None and row["seq"] == self.fail_on_s3_seq and not self.s3_failure_triggered:
            self.s3_failure_triggered = True
            raise ConnectionError(f"Simulated transient S3 timeout on seq={row['seq']}")
        super().ensure_raw(row)


class TestDualWriteRecovery(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
        self.identity = {
            "device_id": "esp32-01",
            "env": "dev",
            "source": "simulated",
            "run_id": "run-01",
        }
        self.payload = {
            "schema_version": 1,
            "device_id": "esp32-01",
            "boot_id": "boot-123",
            "publish_ts": "2026-10-25T11:59:55Z",
            "power_profile": "simulated",
        }
        # Batch of 6 sequential samples (seq 1 to 6)
        self.samples = [
            {
                "seq": str(i),
                "sample_ts": f"2026-10-25T11:59:{10+i:02d}Z",
                "clock_quality": "SYNCED",
                "status": "OK",
                "temperature_c": 25.0 + (i * 0.5),
                "humidity_pct": 60.0 + i,
            }
            for i in range(1, 7)
        ]

    def test_partial_failure_and_same_hash_retry_recovery(self):
        # 1. Initialize store configured to fail on S3 write for seq=3 on the first attempt
        store = FaultyMemoryStore(fail_on_s3_seq=3)

        # Attempt 1: Process samples 1..6 until failure occurs on seq=3
        processed_attempt_1 = []
        with self.assertRaises(ConnectionError) as ctx:
            for s in self.samples:
                row = make_row(self.payload, s, self.identity, "2026-10-25T12:00:00Z", self.now)
                persist(store, row, self.now)
                processed_attempt_1.append(int(s["seq"]))

        self.assertIn("Simulated transient S3 timeout on seq=3", str(ctx.exception))
        # Samples 1 and 2 succeeded; seq=3 failed at S3 step
        self.assertEqual(processed_attempt_1, [1, 2])

        # Verify state after Attempt 1:
        # seq=1,2: intent complete=True in DynamoDB, raw JSON in S3
        self.assertTrue(store.rows[("dev#esp32-01", 1)]["complete"])
        self.assertTrue(store.rows[("dev#esp32-01", 2)]["complete"])
        # seq=3: intent recorded in DynamoDB (complete=False), but missing from S3
        self.assertFalse(store.rows[("dev#esp32-01", 3)]["complete"])
        s3_key_seq3 = store.rows[("dev#esp32-01", 3)]["raw_key"]
        self.assertNotIn(s3_key_seq3, store.objects)

        # 2. Attempt 2 (Retry from SQS redelivery):
        # Retry the entire batch of 6 samples
        later_now = datetime(2026, 10, 25, 12, 0, 30, tzinfo=timezone.utc)
        retry_completed_count = 0
        already_completed_count = 0

        for s in self.samples:
            row = make_row(self.payload, s, self.identity, "2026-10-25T12:00:30Z", later_now)
            _, first_comp = persist(store, row, later_now)
            if first_comp:
                retry_completed_count += 1
            else:
                already_completed_count += 1

        # seq=1,2 were already completed (2 items)
        self.assertEqual(already_completed_count, 2)
        # seq=3 (completed on retry) + seq=4,5,6 (newly completed) = 4 items
        self.assertEqual(retry_completed_count, 4)

        # 3. Final verification: All 6 samples must be complete=True in DynamoDB and present in S3
        for seq_num in range(1, 7):
            key = ("dev#esp32-01", seq_num)
            self.assertIn(key, store.rows)
            self.assertTrue(store.rows[key]["complete"])
            s3_key = store.rows[key]["raw_key"]
            self.assertIn(s3_key, store.objects)


if __name__ == "__main__":
    unittest.main()
