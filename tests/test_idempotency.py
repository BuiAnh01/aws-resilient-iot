import unittest
from datetime import datetime, timezone
from copy import deepcopy
from cloud.storage import MemoryStore, make_row, persist, Conflict


class TestIdempotency(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.now = datetime(2026, 10, 24, 10, 0, 0, tzinfo=timezone.utc)
        self.identity = {
            "device_id": "esp32-01",
            "env": "dev",
            "source": "simulated",
            "run_id": "run-01",
        }
        self.payload = {
            "schema_version": 1,
            "device_id": "esp32-01",
            "boot_id": "boot-111",
            "publish_ts": "2026-10-24T09:59:55Z",
            "power_profile": "simulated",
        }
        self.sample = {
            "seq": "100",
            "sample_ts": "2026-10-24T09:59:50Z",
            "clock_quality": "SYNCED",
            "status": "OK",
            "temperature_c": 28.5,
            "humidity_pct": 65.0,
        }

    def test_first_write_success(self):
        row = make_row(self.payload, self.sample, self.identity, "2026-10-24T10:00:00Z", self.now)
        saved_row, first_completion = persist(self.store, row, self.now)

        self.assertTrue(first_completion)
        self.assertEqual(saved_row["pk"], "dev#esp32-01")
        self.assertEqual(saved_row["seq"], 100)

        stored = self.store.rows[("dev#esp32-01", 100)]
        self.assertTrue(stored["complete"])
        self.assertIn(saved_row["raw_key"], self.store.objects)

    def test_same_hash_retransmission_idempotent(self):
        row1 = make_row(self.payload, self.sample, self.identity, "2026-10-24T10:00:00Z", self.now)
        _, first_comp_1 = persist(self.store, row1, self.now)
        self.assertTrue(first_comp_1)

        # Retry with different ephemeral metadata (reboot, new publish_ts, later received_ts)
        reboot_payload = deepcopy(self.payload)
        reboot_payload["boot_id"] = "boot-222"
        reboot_payload["publish_ts"] = "2026-10-24T10:05:00Z"
        later_now = datetime(2026, 10, 24, 10, 5, 0, tzinfo=timezone.utc)

        row2 = make_row(reboot_payload, self.sample, self.identity, "2026-10-24T10:05:01Z", later_now)
        _, first_comp_2 = persist(self.store, row2, later_now)

        # Idempotent: must succeed without error, but first_completion is False (already completed)
        self.assertFalse(first_comp_2)

        # Data integrity preserved
        stored = self.store.rows[("dev#esp32-01", 100)]
        self.assertTrue(stored["complete"])
        self.assertEqual(stored["sample_hash"], row1["sample_hash"])

    def test_different_hash_conflict_rejected(self):
        row1 = make_row(self.payload, self.sample, self.identity, "2026-10-24T10:00:00Z", self.now)
        persist(self.store, row1, self.now)

        # Conflict: same (pk, seq) but different sensor measurements (temperature changed)
        conflicting_sample = deepcopy(self.sample)
        conflicting_sample["temperature_c"] = 35.0  # altered measurement
        row2 = make_row(self.payload, conflicting_sample, self.identity, "2026-10-24T10:01:00Z", self.now)

        with self.assertRaises(Conflict) as ctx:
            persist(self.store, row2, self.now)

        self.assertIn("reused with different hash", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
