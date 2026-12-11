import base64
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from cloud.canonical import compute_sample_hash
from cloud.validation import load_inventory_devices, validate_body
from simulator.checkpoint import UINT64_MAX, Checkpoint
from simulator.identities import Identity, plan_inventory
from simulator.limits import Limits, verify_live_gate
from simulator.runner import OfflineConnection, Runner

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "simulator/config.example.json").read_text(encoding="utf-8"))


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.checkpoint = Checkpoint(self.path / "seq.sqlite3")

    def run_simulator(self, count, name, factory=None, limits=None):
        output = self.path / name
        output.mkdir()
        entries = load_inventory_devices(plan_inventory("test", count), "dev")
        runner = Runner(
            [Identity(device_id) for device_id in entries], limits or Limits.from_document(CONFIG, count),
            self.checkpoint, "offline:dev", output, 3141, True, connection_factory=factory,
        )
        manifest = runner.run()
        generated = output / "generated.jsonl"
        rows = [json.loads(line) for line in generated.read_text(encoding="utf-8").splitlines()] if generated.exists() else []
        events = [json.loads(line) for line in (output / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        return manifest, rows, entries, events

    def test_checkpoint_is_atomic_persistent_and_uint64(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            values = list(pool.map(lambda _: self.checkpoint.reserve("dev", "sim-x", 0), range(24)))
        self.assertEqual(sorted(map(int, values)), list(range(24)))
        checkpoint = Checkpoint(self.checkpoint.path)
        self.assertEqual(checkpoint.reserve("dev", "sim-x", 0), "24")
        self.assertEqual(checkpoint.reserve("dev", "sim-x", UINT64_MAX), str(UINT64_MAX))
        with self.assertRaises(OverflowError):
            checkpoint.reserve("dev", "sim-x", 0)
        self.assertEqual(checkpoint.reserve("other", "sim-x", 0), "0")

    def test_full_workload_and_wire_contract(self):
        for count in (10, 100):
            report, rows, entries, events = self.run_simulator(count, f"load-{count}")
            self.assertEqual(report["mode"], "offline")
            self.assertEqual(report["status"], "completed")
            self.assertEqual(report["initial_connected"], count)
            self.assertEqual(report["peak_connections"], count)
            self.assertEqual(len(rows), count * 5)
            self.assertEqual(len({(row["device_id"], row["seq"]) for row in rows}), count * 5)
            for row in rows:
                payload = row["payload"]
                envelope = {
                    "client_id": row["device_id"], "topic": row["topic"], "rule_received_ms": 0,
                    "payload_b64": base64.b64encode(json.dumps(payload).encode()).decode(),
                }
                validated, _, _ = validate_body(json.dumps(envelope), entries, "dev")
                self.assertEqual(row["sample_hash"], compute_sample_hash(row["device_id"], validated["samples"][0]))
            first_device = rows[0]["device_id"]
            trace = [event["event"] for event in events if event.get("device_id") == first_device]
            self.assertEqual(
                trace, ["connect_attempt", "connack", "publish_attempt", "puback", "connection_closed"] * 5
            )

    def test_checkpoint_resumes_on_next_run_with_same_seed(self):
        _, first, _, _ = self.run_simulator(1, "first")
        _, second, _, _ = self.run_simulator(1, "second")
        self.assertEqual([row["seq"] for row in second], ["5", "6", "7", "8", "9"])
        for field in ("temperature_c", "humidity_pct"):
            self.assertEqual(
                [row["payload"]["samples"][0][field] for row in first],
                [row["payload"]["samples"][0][field] for row in second],
            )

    def test_partial_ramp_sends_nothing(self):
        class Timeout(OfflineConnection):
            def connect(self, deadline):
                return "connack_timeout"

        report, rows, _, _ = self.run_simulator(
            10, "partial",
            lambda identity: (Timeout if identity.device_id.endswith("001") else OfflineConnection)(lambda delta: None),
        )
        self.assertEqual(report["status"], "ramp_incomplete")
        self.assertEqual(report["initial_connected"], 9)
        self.assertEqual(rows, [])
        self.assertEqual(report["slots"], [])

    def test_puback_timeout_keeps_g_and_does_not_resend(self):
        class Timeout(OfflineConnection):
            def publish(self, topic, payload, deadline):
                return "puback_timeout"

        report, rows, _, events = self.run_simulator(1, "timeout", lambda _: Timeout(lambda delta: None))
        self.assertEqual(report["status"], "slots_incomplete")
        self.assertEqual([row["seq"] for row in rows], ["0", "1", "2", "3", "4"])
        self.assertEqual(sum(event["event"] == "publish_attempt" for event in events), 5)
        self.assertEqual(sum(event["event"] == "puback_timeout" for event in events), 5)

    def test_missed_send_window_is_not_replayed(self):
        # Make the send window too short for 10 devices, skipping config checks, to simulate overload.
        limits = replace(Limits.from_document(CONFIG, 10), publish_per_sec=1, connect_timeout=54)
        report, rows, _, events = self.run_simulator(10, "missed-slot", limits=limits)
        self.assertEqual(report["status"], "slots_incomplete")
        self.assertIn("send_window_missed_after_generation", report["slots"][0]["results"])
        self.assertEqual(len(rows), 50)
        attempts = [event for event in events if event["event"] == "publish_attempt"]
        self.assertEqual(len({event["seq"] + ":" + event["device_id"] for event in attempts}), len(attempts))
        self.assertLess(len(attempts), 50)

    def test_limit_and_live_gate_reject_unverified_or_impossible_workload(self):
        with self.assertRaisesRegex(ValueError, "live gate"):
            verify_live_gate(CONFIG, Limits.from_document(CONFIG, 100))
        too_slow = {"limits": CONFIG["limits"] | {"connect_per_sec": 1}}
        with self.assertRaisesRegex(ValueError, "60-second"):
            Limits.from_document(too_slow, 100)
        with self.assertRaisesRegex(ValueError, "Cohort"):
            plan_inventory("../real-device", 10)

    def test_live_gate_uses_applied_headroom(self):
        gate = {
            "approved": True, "account_id": "123456789012", "region": "ap-southeast-2",
            "endpoint": "example-ats.iot.ap-southeast-2.amazonaws.com",
            "available_connect_per_sec": 10, "available_publish_per_sec": 10,
            "available_max_clients": 100, "quota_evidence": "record A",
            "generator_evidence": "record B", "budget_evidence": "record C",
            "pipeline_evidence": "record D",
        }
        limits = Limits.from_document(CONFIG, 100)
        self.assertEqual(verify_live_gate({"aws_dev": gate}, limits)[-1], gate["endpoint"])
        with self.assertRaisesRegex(ValueError, "verified headroom"):
            verify_live_gate({"aws_dev": gate | {"available_connect_per_sec": 9}}, limits)


if __name__ == "__main__":
    unittest.main()
