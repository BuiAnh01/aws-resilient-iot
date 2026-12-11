import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cloud.canonical import compute_sample_hash
from firmware.tools.bench import report, utc_text


class BenchEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.start = datetime(2026, 11, 23, 9, tzinfo=UTC)
        self.meta = {
            "task": "T1.5", "run_id": "fixture", "env": "dev", "device_id": "esp32-test",
            "firmware_revision": "fixture", "config_label": "test",
            "elf_sha256": "a" * 64, "prerequisites_confirmed": True,
        }
        self.uart, self.ddb, self.s3 = [], [], []
        self.event(-20, "A_BOOT", {
            "device_id": "esp32-test", "boot_id": "boot-test",
            "elf_sha256": "a" * 64, "network_enabled": True,
        })
        self.cycle(-10, 10, True, include_cloud=False)
        self.markers = [(0, "start"), (3, "wifi_off"), (603, "wifi_on"),
                        (620, "wifi_recovered"), (720, "end"), (750, "cloud_drained")]
        for index in range(12):
            self.cycle(5 + index * 60, 11 + index, online=index >= 10)
        self.event(730, "", {})

    def at(self, seconds):
        return utc_text(self.start + timedelta(seconds=seconds))

    def event(self, seconds, name, body):
        self.uart.append({"utc": self.at(seconds),
                          "line": f"\x1b[0;32mI task1: {name} {json.dumps(body)}\x1b[0m"})

    def cycle(self, seconds, seq, online, include_cloud=True):
        # UNSYNCED and READ_ERROR samples are still valid source samples.
        sample = {"seq": str(seq), "sample_ts": None, "clock_quality": "UNSYNCED",
                  "status": "READ_ERROR", "temperature_c": None, "humidity_pct": None}
        self.event(seconds, "A_SAMPLE", {"measured_ms": (seconds + 20) * 1000, "payload": {
            "schema_version": 1, "device_id": "esp32-test", "boot_id": "boot-test",
            "publish_ts": None, "power_profile": "P0", "samples": [sample],
        }})
        self.event(seconds + (1 if online else 19), "A_STATE", {
            "boot_id": "boot-test", "seq": str(seq), "queue": 0 if online else 1,
            "pending": 0 if online else 1, "dropped": "0", "ok": online,
        })
        if include_cloud:
            common = {"env": "dev", "device_id": "esp32-test",
                      "sample_hash": compute_sample_hash("esp32-test", sample)}
            self.ddb.append(dict(common, seq=str(seq), complete=True))
            self.s3.append(dict(common, sample=sample))

    def write(self, name, rows):
        (self.folder / name).write_text("".join(json.dumps(row) + "\n" for row in rows),
                                        encoding="utf-8")

    def manifest(self, *, source_complete=True, include_cloud=True):
        (self.folder / "run.json").write_text(json.dumps(self.meta), encoding="utf-8")
        self.write("uart.jsonl", self.uart)
        self.write("markers.jsonl", [{"utc": self.at(s), "marker": m} for s, m in self.markers])
        if include_cloud:
            self.write("dynamodb.jsonl", self.ddb)
            self.write("s3.jsonl", self.s3)
        return report(self.folder, source_complete=source_complete)[1]

    def test_wifi_outage_checks_both_stores(self):
        manifest = self.manifest()
        self.assertEqual(manifest["status"], "PASS")
        self.assertEqual(manifest["outage"]["wifi_off_s"], 600)
        self.assertEqual(manifest["recorded_downtime_s"], 617)
        self.assertEqual(manifest["reconciliation"]["f_count"], 12)
        self.assertEqual(manifest["reconciliation"]["loss_pct"], 0)

    def test_equal_counts_do_not_hide_missing_or_corrupt_raw(self):
        self.s3[0]["sample"]["clock_quality"] = "SYNCED"
        self.ddb[1]["complete"] = False
        manifest = self.manifest()
        self.assertEqual(manifest["status"], "FAIL")
        self.assertEqual(manifest["reconciliation"]["missing_seq"], ["11", "12"])
        self.assertEqual(manifest["reconciliation"]["conflicting_seq"], ["11"])

    def test_missing_store_or_unconfirmed_source_has_no_loss_number(self):
        for kwargs in ({"include_cloud": False}, {"source_complete": False}):
            with self.subTest(**kwargs):
                manifest = self.manifest(**kwargs)
                self.assertEqual(manifest["status"], "INSUFFICIENT_EVIDENCE")
                self.assertIsNone(manifest["reconciliation"]["loss_pct"])

    def test_no_recovery_is_preserved_as_incomplete(self):
        self.markers = [mark for mark in self.markers if mark[1] != "wifi_recovered"]
        manifest = self.manifest(include_cloud=False)
        self.assertIsNone(manifest["outage"]["wifi_recovered_utc"])
        self.assertFalse(manifest["checks"]["recovery_observed"])
        self.assertEqual(manifest["recorded_downtime_s"], 717)

    def test_drop_counter_change_fails_outage_even_when_both_stores_match(self):
        for row in self.uart:
            if '"seq": "22", "queue":' in row["line"]:
                row["line"] = row["line"].replace('"dropped": "0"', '"dropped": "1"')
        manifest = self.manifest()
        self.assertEqual(manifest["reconciliation"]["status"], "PASS")
        self.assertEqual(manifest["status"], "FAIL")
        self.assertFalse(manifest["checks"]["drop_counter_unchanged"])

    def test_gap_is_not_counted_as_zero_loss(self):
        self.uart = [row for row in self.uart if row["utc"] not in {self.at(65), self.at(84)}]
        manifest = self.manifest()
        self.assertEqual(manifest["coverage"]["unobserved_slots"], [2])
        self.assertEqual(manifest["status"], "INSUFFICIENT_EVIDENCE")
        self.assertIsNone(manifest["reconciliation"]["loss_pct"])

    def test_bench_manifest_candidate_and_partial_coverage(self):
        self.meta.update(task="T1.6", candidate_ref="core-candidate-fixture")
        self.markers = [(0, "start"), (100, "down"), (130, "up"), (722, "end")]
        self.uart = [row for row in self.uart if row["utc"] not in {self.at(65), self.at(84)}]
        manifest = self.manifest(include_cloud=False)
        self.assertEqual(manifest["status"], "READY_FOR_REVIEW")
        self.assertEqual(manifest["coverage"]["observed_slots"], 11)
        self.assertEqual(manifest["coverage"]["tail_s"], 2)
        self.assertEqual(manifest["recorded_downtime_s"], 30)
        self.assertIsNone(manifest["reconciliation"]["loss_pct"])
        self.meta["elf_sha256"] = "b" * 64
        self.assertEqual(self.manifest(include_cloud=False)["status"], "INSUFFICIENT_EVIDENCE")
