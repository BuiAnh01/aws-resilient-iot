import json
from pathlib import Path
import unittest
from cloud.canonical import canonical_sample_bytes, compute_sample_hash


class TestCanonicalHash(unittest.TestCase):
    def setUp(self):
        fixtures_path = Path(__file__).resolve().parents[1] / "contracts" / "canonical-cases.json"
        with open(fixtures_path, "r", encoding="utf-8") as f:
            self.fixtures = json.load(f)

    def test_reboot_and_retransmission_invariance(self):
        case = self.fixtures["case_1_reboot_same_sample"]
        dev_id = case["device_id"]
        sample_1 = case["attempt_1"]["sample"]
        sample_2 = case["attempt_2_after_reboot"]["sample"]

        hash_1 = compute_sample_hash(dev_id, sample_1)
        hash_2 = compute_sample_hash(dev_id, sample_2)

        self.assertEqual(hash_1, hash_2)
        self.assertEqual(len(hash_1), 64)

    def test_unsynced_clock_sample_hash(self):
        case = self.fixtures["case_2_unsynced_clock"]
        dev_id = case["device_id"]
        sample = case["sample"]

        sample_hash = compute_sample_hash(dev_id, sample)
        self.assertEqual(len(sample_hash), 64)

        raw_bytes = canonical_sample_bytes(dev_id, sample)
        self.assertIn(b'"clock_quality":"UNSYNCED"', raw_bytes)
        self.assertIn(b'"sample_ts":null', raw_bytes)

    def test_sensor_read_error_sample_hash(self):
        case = self.fixtures["case_3_sensor_read_error"]
        dev_id = case["device_id"]
        sample = case["sample"]

        sample_hash = compute_sample_hash(dev_id, sample)
        self.assertEqual(len(sample_hash), 64)

        raw_bytes = canonical_sample_bytes(dev_id, sample)
        self.assertIn(b'"status":"READ_ERROR"', raw_bytes)
        self.assertIn(b'"temperature_c":null', raw_bytes)
        self.assertIn(b'"humidity_pct":null', raw_bytes)

    def test_number_formatting_invariance(self):
        dev_id = "esp32-01"
        s1 = {"seq": "1", "sample_ts": None, "clock_quality": "UNSYNCED", "status": "OK", "temperature_c": 28.5, "humidity_pct": 60.0}
        s2 = {"seq": "1", "sample_ts": None, "clock_quality": "UNSYNCED", "status": "OK", "temperature_c": 28.50, "humidity_pct": 60.00}
        self.assertEqual(compute_sample_hash(dev_id, s1), compute_sample_hash(dev_id, s2))

    def test_content_difference_changes_hash(self):
        dev_id = "esp32-01"
        s1 = {"seq": "1", "sample_ts": None, "clock_quality": "UNSYNCED", "status": "OK", "temperature_c": 28.5, "humidity_pct": 60.0}
        s2 = {"seq": "1", "sample_ts": None, "clock_quality": "UNSYNCED", "status": "OK", "temperature_c": 28.6, "humidity_pct": 60.0}
        self.assertNotEqual(compute_sample_hash(dev_id, s1), compute_sample_hash(dev_id, s2))


if __name__ == "__main__":
    unittest.main()
