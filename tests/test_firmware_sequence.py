"""Compile sequence.c against a fake NVS, and check the 100-cycle report of firmware/tools/bench.py."""
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from firmware.tools.bench import p0_report, utc_text

ROOT = Path(__file__).resolve().parents[1]


class SequenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("gcc")
        if compiler is None:
            raise RuntimeError("GCC is required for the firmware host tests")
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        folder = Path(temp.name)
        firmware = ROOT / "firmware" / "main"
        harness = ROOT / "tests" / "firmware"
        flags = [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                 "-I", str(harness / "support"), "-I", str(firmware)]
        seq = firmware / "sequence.c"
        reboot = folder / "reboot.o"
        cls.binary = folder / "test_sequence.exe"
        subprocess.run(flags + ["-Dsequence_init=reboot_sequence_init",
                                 "-Dsequence_next=reboot_sequence_next",
                                 "-c", str(seq), "-o", str(reboot)], check=True)
        subprocess.run(flags + [str(seq), str(reboot), str(harness / "test_sequence.c"),
                                 "-o", str(cls.binary)], check=True)

    def test_sequence_boundary_reboot_and_flash_write_failure(self):
        for case in ("boundary", "reboot", "commit_failure"):
            with self.subTest(case=case):
                subprocess.run([str(self.binary), case], check=True)


class P0ReportTests(unittest.TestCase):
    def report(self, *, count=100, network_enabled=True, bad_gap=False, offline=False):
        epoch = datetime(2026, 11, 26, tzinfo=UTC)
        lines = []

        def add(seconds, label, event):
            lines.append(json.dumps({"utc": utc_text(epoch + timedelta(seconds=seconds)),
                                     "line": f"I task1: {label} {json.dumps(event)}"}))

        add(0, "A_BOOT", {"device_id": "esp32-01", "boot_id": "boot-fixture",
                          "elf_sha256": "a" * 64, "network_enabled": network_enabled})
        for i in range(count):
            measured_s = 1 + 60 * i + (60 if bad_gap and i >= 3 else 0)
            seq = str(i + 10)
            sample = {"seq": seq, "sample_ts": None, "clock_quality": "UNSYNCED",
                      "status": "OK", "temperature_c": 24.0, "humidity_pct": 59.0}
            add(measured_s, "A_SAMPLE", {"measured_ms": measured_s * 1000, "payload": {
                "schema_version": 1, "device_id": "esp32-01", "boot_id": "boot-fixture",
                "publish_ts": None, "power_profile": "P0", "samples": [sample],
            }})
            add(measured_s + 1, "A_STATE", {
                "seq": seq, "boot_id": "boot-fixture", "ok": not offline,
                "queue": min(20, i + 1) if offline else 0, "pending": int(offline),
                "dropped": str(max(0, i - 19) if offline else 0),
            })
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "uart.jsonl"
            path.write_text("\n".join(lines), encoding="utf-8")
            return p0_report(path)

    def test_complete_run_has_100_samples_and_99_intervals(self):
        result = self.report()
        self.assertEqual(result["status"], "READY_FOR_REVIEW")
        self.assertEqual(result["checked_gaps"], 99)

    def test_short_or_network_disabled_run_stays_incomplete(self):
        for result in (self.report(count=99), self.report(network_enabled=False)):
            self.assertEqual(result["status"], "INSUFFICIENT_EVIDENCE")

    def test_missed_cycle_is_reported(self):
        result = self.report(bad_gap=True)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["bad_gap_cycles"], [4])

    def test_offline_overflow_report_names_first_drop_cycle(self):
        result = self.report(count=21, network_enabled=False, offline=True)
        self.assertEqual(result["overflow_observed_seq"], ["30"])
        self.assertEqual(result["max_drop_counter"], 1)
