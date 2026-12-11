"""Publish one simulated sample as sim-001 to check the dev pipeline end to end.

Usage: python scripts/smoke_publish.py <iot_endpoint> [seq] [temperature_c]
Other device/environment: set DEVICE and ENV, e.g. DEVICE=rb-sim-001 ENV=rebuild.

- No seq: a new seq (current Unix time) is used.
- Same seq and temperature again: a duplicate; the consumer stores nothing new.
- Same seq, different temperature: a conflict; the message is retried, then moved to the DLQ.
"""

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from paho.mqtt import client as mqtt

DEVICE = os.environ.get("DEVICE", "sim-001")
ENV = os.environ.get("ENV", "dev")
CERTS = Path(__file__).resolve().parents[1] / ".local" / "certs"

endpoint = sys.argv[1]
seq = sys.argv[2] if len(sys.argv) > 2 else str(int(time.time()))
temperature = float(sys.argv[3]) if len(sys.argv) > 3 else 25.5
topic = f"cc/{ENV}/{DEVICE}/telemetry"
now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

payload = {
    "schema_version": 1,
    "device_id": DEVICE,
    "boot_id": "smoke-test",
    "publish_ts": now,
    "power_profile": "simulated",
    "samples": [{
        "seq": seq,
        "sample_ts": None,  # fixed, so resending the same seq gives the same content
        "clock_quality": "UNSYNCED",
        "status": "OK",
        "temperature_c": temperature,
        "humidity_pct": 60.0,
    }],
}

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=DEVICE)
client.tls_set(
    ca_certs=str(CERTS / "root_ca.pem"),
    certfile=str(CERTS / DEVICE / "device_cert.crt"),
    keyfile=str(CERTS / DEVICE / "private.key"),
)
client.connect(endpoint, 8883)
client.loop_start()
info = client.publish(topic, json.dumps(payload), qos=1)
info.wait_for_publish(timeout=10)
client.loop_stop()
client.disconnect()

if not info.is_published():
    sys.exit("No PUBACK within 10 s")
print(f"PUBACK received: device={DEVICE} seq={seq} temperature_c={temperature}")
