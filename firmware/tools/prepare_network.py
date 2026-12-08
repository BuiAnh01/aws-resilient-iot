"""Generate private C config before PlatformIO/CMake; never print credentials."""
from pathlib import Path
import json
import re
import os

try:
    Import("env")
except NameError:
    ROOT = Path(__file__).resolve().parents[2]
    PLATFORMIO = False
else:
    # SCons không cung cấp __file__ trong namespace extra_script.
    ROOT = Path(env.subst("$PROJECT_DIR")).parent
    PLATFORMIO = True
# Có thể chọn config khác để kiểm build; mặc định vẫn là config riêng của máy.
CONFIG = Path(os.environ.get("CO3141_NETWORK_CONFIG", ROOT / ".local" / "firmware-network.json"))


def generate(output: Path) -> None:
    config = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    enabled = config.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be a JSON boolean")
    device = config.get("device_id", "esp32-01")
    env_name = config.get("env", "dev")
    for label, value, limit in [("device_id", device, 64), ("env", env_name, 32)]:
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1," + str(limit) + r"}", value):
            raise ValueError(f"Invalid {label}")
    values = {"NETWORK_DEVICE_ID": device, "NETWORK_TOPIC": f"cc/{env_name}/{device}/telemetry"}
    if enabled:
        endpoint = config.get("mqtt_endpoint", "")
        if not isinstance(endpoint, str) or not re.fullmatch(r"[A-Za-z0-9.-]+", endpoint) or "YOUR_" in endpoint:
            raise ValueError("Set mqtt_endpoint to the real AWS IoT hostname, without scheme or port")
        ssid, password = config.get("wifi_ssid", ""), config.get("wifi_password", "")
        if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32 or "\x00" in ssid:
            raise ValueError("WiFi SSID must contain 1..32 UTF-8 bytes")
        if not isinstance(password, str) or len(password.encode()) > 63 or "\x00" in password:
            raise ValueError("Invalid WiFi password")
        values.update(NETWORK_WIFI_SSID=ssid, NETWORK_WIFI_PASSWORD=password,
                      NETWORK_MQTT_URI=f"mqtts://{endpoint}:8883")
        for key, macro in [("root_ca", "NETWORK_ROOT_CA"), ("client_cert", "NETWORK_CLIENT_CERT"),
                           ("private_key", "NETWORK_PRIVATE_KEY")]:
            # Paths in config are relative to repo root; values never appear in stdout.
            pem = (ROOT / config[key]).read_text(encoding="ascii")
            if "-----BEGIN " not in pem or "\x00" in pem:
                raise ValueError(f"Invalid PEM file for {key}")
            values[macro] = pem
    else:
        for macro in ["NETWORK_WIFI_SSID", "NETWORK_WIFI_PASSWORD", "NETWORK_MQTT_URI",
                      "NETWORK_ROOT_CA", "NETWORK_CLIENT_CERT", "NETWORK_PRIVATE_KEY"]:
            values[macro] = ""
    text = "// Generated private config. Do not commit this file or firmware binaries with real keys.\n#pragma once\n"
    text += f"#define NETWORK_ENABLED {int(enabled)}\n"
    for key, value in values.items():
        text += f"#define {key} {json.dumps(value, ensure_ascii=True)}\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    if not output.exists() or output.read_text(encoding="utf-8") != text:
        output.write_text(text, encoding="utf-8")


# SCons executes this pre-script before ESP-IDF configures the component.
if not PLATFORMIO:
    if __name__ == "__main__":
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--output", type=Path, required=True)
        generate(parser.parse_args().output)
else:
    generate(ROOT / "firmware" / ".pio" / "network" / "network_config.h")
