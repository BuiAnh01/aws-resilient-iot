"""Unit tests for IoT Telemetry validation and Rule envelope decoding."""

import base64
from copy import deepcopy
import json
import unittest

from cloud.validation import InvalidMessage, load_inventory_devices, validate_body


class TestValidation(unittest.TestCase):
    def setUp(self):
        """Initialize standard baseline fixtures before each test."""
        self.env = "dev"
        self.inventory_doc = {
            "schema_version": 1,
            "devices": [
                {
                    "device_id": "sim-001",
                    "thing_name": "sim-001",
                    "client_id": "sim-001",
                    "env": "dev",
                    "source": "simulated",
                    "run_id": "run-001",
                }
            ],
        }
        self.devices = load_inventory_devices(self.inventory_doc, self.env)

        # Baseline valid telemetry-v1 payload
        self.valid_payload = {
            "schema_version": 1,
            "device_id": "sim-001",
            "boot_id": "boot-20261104-001",
            "publish_ts": "2026-11-04T15:50:00Z",
            "power_profile": "simulated",
            "samples": [
                {
                    "seq": "100",
                    "sample_ts": "2026-11-04T15:50:00Z",
                    "clock_quality": "SYNCED",
                    "status": "OK",
                    "temperature_c": 28.4,
                    "humidity_pct": 65.2,
                }
            ],
        }

    def _wrap_envelope(self, payload: dict, client_id=None, topic=None, rule_received_ms=1700000000000):
        """Helper to serialize payload into SQS Rule envelope JSON string."""
        wire_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        payload_b64 = base64.b64encode(wire_bytes).decode("ascii")
        envelope = {
            "payload_b64": payload_b64,
            "client_id": client_id or payload["device_id"],
            "topic": topic or f"cc/{self.env}/{payload['device_id']}/telemetry",
            "rule_received_ms": rule_received_ms,
        }
        return json.dumps(envelope)

    # ══════════════════════════════════════════════════════════════════════
    # VALID INPUT TEST CASES
    # ══════════════════════════════════════════════════════════════════════

    def test_valid_payload_success(self):
        """Happy path: Valid message envelope and payload decode successfully."""
        body = self._wrap_envelope(self.valid_payload)
        payload, entry, received = validate_body(body, self.devices, self.env)
        self.assertEqual(payload["device_id"], "sim-001")
        self.assertEqual(entry["source"], "simulated")
        self.assertTrue(received.endswith("Z"))

    def test_valid_uint64_max_boundary(self):
        """Boundary test: Support maximum uint64 ceiling (2^64 - 1)."""
        payload = deepcopy(self.valid_payload)
        payload["samples"][0]["seq"] = str(2**64 - 1)  # "18446744073709551615"
        body = self._wrap_envelope(payload)
        decoded, _, _ = validate_body(body, self.devices, self.env)
        self.assertEqual(decoded["samples"][0]["seq"], "18446744073709551615")

    def test_valid_unsynced_and_read_error(self):
        """Conditional contract: UNSYNCED and READ_ERROR enforce null fields."""
        payload = deepcopy(self.valid_payload)
        payload["publish_ts"] = None
        payload["samples"][0].update(
            sample_ts=None,
            clock_quality="UNSYNCED",
            status="READ_ERROR",
            temperature_c=None,
            humidity_pct=None,
        )
        body = self._wrap_envelope(payload)
        decoded, _, _ = validate_body(body, self.devices, self.env)
        self.assertIsNone(decoded["samples"][0]["sample_ts"])
        self.assertIsNone(decoded["samples"][0]["temperature_c"])

    # ══════════════════════════════════════════════════════════════════════
    # INVALID INPUT TEST CASES
    # ══════════════════════════════════════════════════════════════════════

    def test_reject_seq_exceeding_uint64(self):
        """Reject sequence number exceeding uint64 ceiling (2^64)."""
        payload = deepcopy(self.valid_payload)
        payload["samples"][0]["seq"] = str(2**64)  # "18446744073709551616"
        body = self._wrap_envelope(payload)
        with self.assertRaises(InvalidMessage):
            validate_body(body, self.devices, self.env)

    def test_reject_duplicate_seq_within_batch(self):
        """Reject packet containing duplicate sequence numbers across samples."""
        payload = deepcopy(self.valid_payload)
        dup_sample = deepcopy(payload["samples"][0])
        payload["samples"].append(dup_sample)  # Both samples have seq="100"
        body = self._wrap_envelope(payload)
        with self.assertRaises(InvalidMessage):
            validate_body(body, self.devices, self.env)

    def test_reject_oversized_payload_over_2048_bytes(self):
        """Reject raw wire payload exceeding the 2048-byte limit."""
        payload = deepcopy(self.valid_payload)
        payload["boot_id"] = "x" * 2000  # Inflates raw wire payload > 2048 B
        body = self._wrap_envelope(payload)
        with self.assertRaises(InvalidMessage):
            validate_body(body, self.devices, self.env)

    def test_reject_malformed_timestamp_abcz(self):
        """Reject non-date string even if ending in Z (e.g. 'abcZ')."""
        payload = deepcopy(self.valid_payload)
        payload["samples"][0]["sample_ts"] = "abcZ"
        body = self._wrap_envelope(payload)
        with self.assertRaises(InvalidMessage):
            validate_body(body, self.devices, self.env)

    def test_reject_local_timezone_offset(self):
        """Reject timestamps with non-UTC local timezone offsets (+07:00)."""
        payload = deepcopy(self.valid_payload)
        payload["samples"][0]["sample_ts"] = "2026-11-04T15:50:00+07:00"
        body = self._wrap_envelope(payload)
        with self.assertRaises(InvalidMessage):
            validate_body(body, self.devices, self.env)

    def test_reject_identity_mismatch_spoofing(self):
        """Anti-spoofing: Reject envelope client_id mismatching device_id."""
        body = self._wrap_envelope(self.valid_payload, client_id="hacker-device")
        with self.assertRaises(InvalidMessage):
            validate_body(body, self.devices, self.env)

    def test_reject_topic_mismatch(self):
        """Reject topic with mismatched environment prefix (cc/prod on dev)."""
        body = self._wrap_envelope(self.valid_payload, topic="cc/prod/sim-001/telemetry")
        with self.assertRaises(InvalidMessage):
            validate_body(body, self.devices, self.env)

    def test_reject_strict_json_duplicates_and_nan(self):
        """Reject non-standard JSON: duplicate keys and non-finite numbers (NaN/Infinity)."""
        # Duplicate keys
        dup_wire = '{"schema_version":1,"device_id":"sim-001","device_id":"fake"}'
        env_dup = json.dumps({
            "payload_b64": base64.b64encode(dup_wire.encode()).decode(),
            "client_id": "sim-001",
            "topic": "cc/dev/sim-001/telemetry",
            "rule_received_ms": 1700000000000,
        })
        with self.assertRaises(InvalidMessage):
            validate_body(env_dup, self.devices, self.env)

        # Non-finite number (NaN)
        nan_wire = '{"temperature_c": NaN}'
        env_nan = json.dumps({
            "payload_b64": base64.b64encode(nan_wire.encode()).decode(),
            "client_id": "sim-001",
            "topic": "cc/dev/sim-001/telemetry",
            "rule_received_ms": 1700000000000,
        })
        with self.assertRaises(InvalidMessage):
            validate_body(env_nan, self.devices, self.env)


if __name__ == "__main__":
    unittest.main()
