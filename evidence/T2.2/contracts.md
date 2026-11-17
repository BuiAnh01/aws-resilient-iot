# Evidence T2.2@base: Schema & Contract Sign-off

- **Task ID:** `T2.2@base`
- **Producer:** Member B
- **Consumers:** Member A
- **Reviewer:** Member C
- **Status:** `READY`

---

## 1. Delivered Artifacts

- **Schema:** `contracts/telemetry-v1.schema.json` (JSON Schema Draft 2020-12, strict < 2 KiB wire limit).
- **Example Payload:** `contracts/telemetry-example.json` (Canonical valid single-sample payload).
- **Firmware C Header:** `contracts/telemetry.h` (`sample_t` struct, `STORE_CAPACITY = 20`, `STORE_BATCH_MAX = 6`).
- **Integration Spec:** `contracts/INTEGRATION.md` (Detailed wire format, envelope, and idempotency rules).

---

## 2. Verified Constraints

- **Wire Payload Size:** Bounded under 2048 bytes (single sample ~360 B, max 6-sample batch ~1.1 KiB).
- **Sequence Number:** Encoded as string representation of `uint64` (`^(0|[1-9][0-9]{0,19})$`) to avoid IEEE-754 precision loss.
- **Batching:** `samples` array constrained to `1..6` items for catch-up retransmission.
- **Timestamp & Clock Quality:**
  - `sample_ts` strictly ISO-8601 UTC ending in `Z`. Timezone offsets (e.g., `+07:00`) are rejected.
  - If `clock_quality == "UNSYNCED"`, `sample_ts` must be `null` to avoid epoch-1970 data corruption.
- **Read Error Handling:** If `status == "READ_ERROR"`, both `temperature_c` and `humidity_pct` must be `null`.
- **Identity Isolation:** Wire payload excludes `env`, `run_id`, and `topic`. Broker injects trusted metadata via Rule envelope (`client_id`, `topic`, `rule_received_ms`).

---

## 3. Storage Handoff for Member C

- **DynamoDB Table Key Schema:**
  - Partition Key (PK): `env#device_id` (String)
  - Sort Key (SK): `seq` (Number)
  - Deduplication: `sample_hash` (SHA-256 of canonical immutable fields)
  - Expiration: `expires_at` (TTL 30 days)

---
