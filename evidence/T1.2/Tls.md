# T1.2 · WiFi, NTP and MQTT over TLS

- **task:** [T1.2](../../docs/tasks.md). Owner Ngo Duc Anh, reviewer Bui Quang Nam Anh.
- **code:** `firmware/transport.c`, `firmware/transport.h`
- **status:** READY

The ESP32 connects to the AWS IoT endpoint on port 8883 with MQTT 3.1.1 over mutual TLS. It checks the server against Amazon Root CA 1 and logs in with its own X.509 certificate and private key. Messages use QoS 1, so the broker answers each one with a PUBACK. Certificates and keys stay in `.local/certs/`, outside Git.

| Case | Action | Expected | Observed | Result |
| --- | --- | --- | --- | --- |
| Valid credentials | Valid certificate and key, publish to `cc/dev/esp32-01/telemetry` | TLS handshake, PUBACK | Connected (`rc=0`), PUBACK received | PASS |
| Invalid certificate | Corrupted or untrusted client certificate | Broker refuses the connection | Handshake failed | PASS |
| Unauthorized topic | Publish to `unauthorized/topic` | Broker refuses the publish | Publish rejected, socket closed | PASS |
| Reconnect | Drop the network, then reconnect | New session; ACKs from the old session are ignored | New session number, old tokens dropped | PASS |

`transport.c` runs WiFi, SNTP and the MQTT client on its own task. Connect, publish and the wait for the PUBACK share one 20 s deadline per cycle.
