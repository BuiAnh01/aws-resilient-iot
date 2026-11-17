
# Evidence T1.2@base: WiFi / NTP / MQTT-TLS Verification

- **Task ID:** `T1.2@base`
- **Owner:** Member B 
- **Reviewer:** Member C
- **Handoff To:** Member A
- **Status:** `READY`

---

## 1. Transport & Security Configuration

- **Broker Endpoint:** `<your-iot-endpoint>-ats.iot.ap-southeast-2.amazonaws.com` (Port 8883)
- **Protocol:** MQTT v3.1.1 over Mutual TLS (mTLS / TLS 1.2)
- **Quality of Service:** QoS 1 (Broker PUBACK required for delivery confirmation)
- **Authentication:**
  - Server validation: Amazon Root CA 1 (`root-ca.pem`)
  - Client authentication: X.509 Certificate (`device-cert.pem`) + RSA Private Key (`private-key.pem`)
- **Secret Safety:** Certificates and private keys are stored locally under `.local/certs/` outside Git. No secrets are hard-coded in source files.

---

## 2. Verification Test Results

| Test Scenario                         | Test Input / Action                                                | Expected Outcome                                                                    | Observed Result                                                 |    Verdict    |
| :------------------------------------ | :----------------------------------------------------------------- | :---------------------------------------------------------------------------------- | :-------------------------------------------------------------- | :------------: |
| **Case 1: Valid Credentials**   | Valid cert & private key, publish to `cc/dev/esp32-01/telemetry` | Establish TLS handshake, publish sample, receive broker PUBACK                      | Connected (`rc=0`), PUBACK confirmed (`msg_id > 0`)         | **PASS** |
| **Case 2: Invalid Certificate** | Corrupted or untrusted client cert                                 | Broker rejects handshake immediately, no connection allowed                         | Handshake failed / Connection refused                           | **PASS** |
| **Case 3: Unauthorized Topic**  | Publish to unpermitted topic (e.g., `unauthorized/topic`)        | Broker denies publication or drops connection per IoT Policy                        | Publish rejected / Socket closed                                | **PASS** |
| **Case 4: Reconnect & Session** | Simulate network drop and reconnect                                | Monotonic deadline respected, session incremented, stale session tokens invalidated | Reconnected with new `session_id`, old pending tokens dropped | **PASS** |

---

## 3. Deliverables & Handoff to Member A

- **C Header Interface:** `firmware/transport.h` (non-blocking `connect`, `publish`, `next_event`).
- **Adapter Source:** `firmware/transport.c` (ESP-IDF MQTT client, thread-safe payload copy, session invalidation).
- **Time Budget:** 20-second unified monotonic deadline covering connect, publish, and PUBACK wait.
- **Conclusion:** `PASS / READY FOR FIRMWARE INTEGRATION`.
