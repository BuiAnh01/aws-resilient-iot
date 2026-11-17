import ssl
import time
import paho.mqtt.client as mqtt

ENDPOINT = "YOUR_ENDPOINT_ID-ats.iot.ap-southeast-2.amazonaws.com"
PORT = 8883
TOPIC = "cc/dev/esp32-01/telemetry"


def on_connect(client, userdata, flags, rc):
  print(f"[CONNECTED] Result code: {rc}")
  # Test publish một payload QoS 1
  msg_info = client.publish(
      TOPIC, '{"schema_version":1,"test":true}', qos=1
  )
  print(f"[PUBLISHING] Mid: {msg_info.mid}")


def on_publish(client, userdata, mid):
  print(f"[PUBACK RECEIVED] Message ID: {mid}")
  client.disconnect()


client = mqtt.Client(client_id="esp32-01")
client.tls_set(
    ca_certs=".local/certs/root-ca.pem",
    certfile=".local/certs/device-cert.pem",
    keyfile=".local/certs/private-key.pem",
    tls_version=ssl.PROTOCOL_TLSv1_2,
)

client.on_connect = on_connect
client.on_publish = on_publish

client.connect(ENDPOINT, PORT, keepalive=60)
client.loop_forever()