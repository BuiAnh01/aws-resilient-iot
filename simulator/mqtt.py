import threading
import time
from collections.abc import Callable

from paho.mqtt import client as mqtt

from simulator.identities import Identity


class MqttConnection:
    def __init__(self, identity: Identity, endpoint: str, on_change: Callable[[int], None]):
        self.endpoint = endpoint
        self.on_change = on_change
        self.ready = threading.Event()
        self.lock = threading.Lock()
        self.connected = False
        self.closed = False
        self.loop_started = False
        self.result = "connack_timeout"
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=identity.device_id,
            clean_session=True,
            protocol=mqtt.MQTTv311,
            reconnect_on_failure=False,
        )
        self.client.tls_set_context(identity.context)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        with self.lock:
            if self.closed:
                return
            self.result = f"connack_refused:{reason_code}" if reason_code.is_failure else "connack"
            if not reason_code.is_failure:
                self.connected = True
                self.on_change(1)
            self.ready.set()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        with self.lock:
            if self.connected:
                self.connected = False
                self.on_change(-1)
            if not self.ready.is_set():
                self.result = "disconnected_before_connack"
                self.ready.set()

    def is_connected(self) -> bool:
        with self.lock:
            return self.connected

    def connect(self, deadline: float) -> str:
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return "connect_window_missed"
            self.client.connect_timeout = remaining
            rc = self.client.connect(self.endpoint, port=8883, keepalive=60)
            if rc != mqtt.MQTT_ERR_SUCCESS:
                return f"connect_error:{rc}"
            self.loop_started = self.client.loop_start() == mqtt.MQTT_ERR_SUCCESS
            if not self.loop_started:
                return "network_loop_error"
            if not self.ready.wait(max(0.0, deadline - time.monotonic())) or time.monotonic() >= deadline:
                return "connack_timeout"
            return self.result
        except (OSError, ValueError, RuntimeError) as exc:
            return f"connect_error:{type(exc).__name__}"

    def publish(self, topic: str, payload: bytes, deadline: float) -> str:
        try:
            if time.monotonic() >= deadline:
                return "send_window_missed_after_generation"
            info = self.client.publish(topic, payload, qos=1, retain=False)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                return f"publish_error:{info.rc}"
            info.wait_for_publish(max(0.0, deadline - time.monotonic()))
            return "puback" if info.is_published() else "puback_timeout"
        except (OSError, ValueError, RuntimeError) as exc:
            return f"publish_error:{type(exc).__name__}"

    def close(self) -> None:
        with self.lock:
            self.closed = True
        try:
            self.client.disconnect()
        finally:
            if self.loop_started:
                self.client.loop_stop()
            # Update the counter if the socket closed before the callback ran.
            with self.lock:
                if self.connected:
                    self.connected = False
                    self.on_change(-1)
