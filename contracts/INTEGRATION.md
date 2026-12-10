# Telemetry Interface Specification (Contract T2.2)

- **Contract ID:** `T2.2@base`
- **Producer / Owner:** Member B (Cloud Ingestion & Consumer)
- **Consumers:** Member A (Firmware & Simulator), Member C (Infra & Analytics)
- **Reviewer:** Member C (Infra & Analytics)
- **Scope:** Tier 0 Core Implementation (Real ESP32 P0 profile & 10/100 Simulator identities)

---

## 1. Architectural Invariants & Constraints

1. **Maximum Payload Size:** The current consumer rejects lengths **>= 2048 bytes**. Firmware therefore emits at most **2047 wire bytes**, with a separate NUL terminator in its 2048-byte C buffer. This matches `cloud/validation.py`.
2. **Publish Topic & QoS:**
   - MQTT Topic: `cc/{env}/{device_id}/telemetry` (e.g., `cc/dev/esp32-01/telemetry`).
   - QoS Level: **QoS 1** (At-least-once delivery with broker PUBACK).
3. **RAM Queue & Catch-up Batching:**
   - The device buffers up to **20 samples** (`STORE_CAPACITY = 20`) in RAM during network disconnects.
   - When reconnecting, the device transmits batches of **1 to 6 samples** (`STORE_BATCH_MAX = 6`) per MQTT packet.
   - Normal steady state publishes 1 sample every 60 seconds.
4. **Sequence Numbers (`seq`):**
   - Must be formatted as an **unsigned 64-bit integer serialized as a JSON string** (`"seq": "1024"`).
   - Sequence numbers must be strictly monotonic and persisted across reboots via a dedicated non-volatile storage partition (`seq_nvs`). Sequence numbers are never reset or reused.
5. **Sample Immutability:**
   - Retransmitted samples must preserve the exact original measurements, timestamps, and sequence numbers. Modifying readings for an already-emitted `seq` is strictly forbidden.
6. **No Leaked Environment Metadata:**
   - Wire payloads must **not** contain `env`, `run_id`, or `topic`. The AWS IoT Rule injects trusted connection metadata into an outer envelope before pushing to SQS.

---

## 2. Wire Payload Field Definitions

### Top-Level Object

| Field | Type | Required | Description |
| :--- | :--- | :---: | :--- |
| `schema_version` | Integer | Yes | Constant integer `1`. |
| `device_id` | String | Yes | Pattern `^[A-Za-z0-9_-]{1,64}$`. Must match the TLS Thing certificate identity. |
| `boot_id` | String | Yes | Ephemeral string (1–64 chars) generated per ESP32 boot cycle. |
| `publish_ts` | String / Null | Yes | ISO 8601 UTC timestamp (`YYYY-MM-DDTHH:MM:SSZ`) at publication time, or `null` if unsynced. |
| `power_profile` | String | Yes | Enum: `["P0", "P1", "simulated"]`. Tier 0 physical hardware uses `"P0"`. |
| `samples` | Array | Yes | Array of 1 to 6 sample objects (`minItems: 1`, `maxItems: 6`). |

### Sample Object (`samples[]`)

| Field | Type | Required | Description |
| :--- | :--- | :---: | :--- |
| `seq` | String | Yes | Decimal representation of `uint64` ($0 \le seq \le 2^{64}-1$). No duplicates within one packet. |
| `sample_ts` | String / Null | Yes | ISO 8601 UTC timestamp ending in `Z` if `clock_quality == "SYNCED"`; must be `null` if `UNSYNCED`. |
| `clock_quality` | String | Yes | Enum: `["SYNCED", "UNSYNCED"]`. |
| `status` | String | Yes | Enum: `["OK", "READ_ERROR"]`. |
| `temperature_c` | Float / Null | Yes | Floating-point degrees Celsius ($-40.0 \le t \le 125.0$) if `OK`; must be `null` if `READ_ERROR`. |
| `humidity_pct` | Float / Null | Yes | Floating-point relative humidity ($0.0 \le h \le 100.0$) if `OK`; must be `null` if `READ_ERROR`. |

---

## 3. Trusted Rule Envelope (SQS to Lambda Consumer)

The AWS IoT Core Rule wraps the device's wire payload in an envelope using broker-authenticated attributes:

```json
{
  "payload_b64": "<base64_encoded_raw_json>",
  "client_id": "esp32-01",
  "topic": "cc/dev/esp32-01/telemetry",
  "rule_received_ms": 1792368000000
}
```

The Lambda consumer validates:
`envelope.client_id == payload.device_id == inventory.device_id`. Any discrepancy results in immediate rejection.

---

## 4. Idempotency & Conflict Detection (Canonical Hashing)

For each sample in the array, the Consumer computes a canonical SHA-256 hash across immutable measurement fields:

$$\text{Canonical Object} = \{\text{"clock\_quality"}, \text{"device\_id"}, \text{"humidity\_pct"}, \text{"sample\_ts"}, \text{"seq"}, \text{"status"}, \text{"temperature\_c"}\}$$

- **New Sample:** `(device_id, seq)` not found in DynamoDB $\to$ Insert into DynamoDB and append to S3 Raw.
- **Duplicate Sample:** `(device_id, seq)` exists and hash matches $\to$ Acknowledge SQS message, skip writes (Idempotent OK).
- **Conflicting Sample:** `(device_id, seq)` exists but hash differs $\to$ Emit error metric and forward packet to Dead-Letter Queue (DLQ).

## 5. Firmware integration notes (T1.4)

- `firmware/main/sample.h` includes this directory's `telemetry.h`; there is one shared `sample_t`, using integer milli-units and frozen measurement time/clock quality.
- The firmware encoder is `firmware/main/telemetry.c/.h`. It serializes milli-units as JSON numbers in Celsius/percent and `seq` as a decimal string.
- `publish_ts` may change between attempts. The canonical sample fields remain unchanged, including samples measured before NTP synchronization.
- Delivery owns the queue on the application task. MQTT callbacks enqueue events and never delete samples. ACK matching requires both packet ID and the per-client session token.
- `transport_connect`, `transport_publish`, and `transport_next_event` share an absolute monotonic deadline. Potentially blocking MQTT APIs run on a worker; the application stops waiting at the deadline and requests cancellation. FreeRTOS scheduling and worker cleanup are not hard real-time guarantees and must be measured on the actual board.
- Configuration and tests: see `firmware/T1_4_TESTfirmware/README.md`. The previous READY evidence is B's handoff record, not proof that this integrated firmware passed a live bench run.
