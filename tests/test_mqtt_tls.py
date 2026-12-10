import json
import os
import sys
import ssl
import time
import paho.mqtt.client as mqtt

# File paths for configuration and TLS certificates
CONFIG_FILE = ".local/mqtt.json"
ROOT_CA = ".local/certs/root-ca.pem"
DEVICE_CERT = ".local/certs/device-cert.pem"
PRIVATE_KEY = ".local/certs/private-key.pem"

# 1. Verify existence of TLS certificate files
for path in [ROOT_CA, DEVICE_CERT, PRIVATE_KEY]:
    if not os.path.exists(path):
        print(f"[ERROR] Missing credential file: {path}")
        print("[ERROR] Please place your certificates in .local/certs/")
        sys.exit(1)

# 2. Load configuration from .local/mqtt.json
if os.path.exists(CONFIG_FILE):
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        config = json.load(f)
    ENDPOINT = config.get("endpoint", "").strip()
    CLIENT_ID = config.get("client_id", "esp32-01").strip()
    TOPIC = config.get("topic", f"cc/dev/{CLIENT_ID}/telemetry").strip()
else:
    print(f"[ERROR] Configuration file not found: {CONFIG_FILE}")
    print("[ERROR] Please create .local/mqtt.json with endpoint, client_id, and topic.")
    sys.exit(1)

if not ENDPOINT:
    print(f"[ERROR] 'endpoint' field is empty in {CONFIG_FILE}")
    sys.exit(1)

PORT = 8883
TOPIC = "cc/dev/esp32-01/telemetry"

def on_connect(client, userdata, flags, rc):
    print(f"[CONNECTED] Result code: {rc}")
    if rc == 0:
        print("[SUCCESS] TLS Handshake succeeded with AWS IoT Core!")
        # Test publish a QoS 1 payload
        msg_info = client.publish(
            TOPIC, '{"schema_version":1,"test":true}', qos=1
        )
        print(f"[PUBLISHING] Mid: {msg_info.mid}")
    else:
        print(f"[FAILED] Connect failed with code {rc}")

def on_publish(client, userdata, mid):
    print(f"[PUBACK RECEIVED] Message ID: {mid} - Broker confirmed receipt!")
    client.disconnect()

client = mqtt.Client(client_id=CLIENT_ID)
client.tls_set(
    ca_certs=ROOT_CA,
    certfile=DEVICE_CERT,
    keyfile=PRIVATE_KEY,
    tls_version=ssl.PROTOCOL_TLSv1_2,
)

client.on_connect = on_connect
client.on_publish = on_publish

print(f"Connecting to {ENDPOINT}:{PORT}...")
client.connect(ENDPOINT, PORT, keepalive=60)
client.loop_forever()