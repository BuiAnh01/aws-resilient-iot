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

## 2. Ingestion Validation Categories & Verified Constraints

All cloud-side validation logic implemented in `cloud/validation.py` is categorized into three strict tiers:

### Group A: Mandatory Checks
- **Wire Payload Size:** Bounded strictly under 2048 bytes (single sample ~360 B, max 6-sample batch ~1.1 KiB). SQS body envelope bounded to $\le 16\text{ KiB}$.
- **Schema Compliance:** Strict validation against Draft 2020-12 schema (`schema_version`, `device_id`, `boot_id`, `publish_ts`, `power_profile`, `samples` array of 1..6 items).
- **Sequence Number Bounds & Uniqueness:**
  - Encoded as string representation of `uint64` (`^(0|[1-9][0-9]{0,19})$`) to avoid IEEE-754 precision loss.
  - Value bounded strictly: $0 \le \text{seq} \le 2^{64}-1$ (`18446744073709551615`).
  - Intra-packet duplicate sequence numbers rejected immediately via tracking set.
- **Zero-Trust Identity Cross-Check:**
  - Strict equality: `envelope.client_id == payload.device_id == inventory.device_id`.
  - Ingestion topic pattern matching: `cc/{env}/{device_id}/telemetry`.
  - Ingestion rule metadata validation: `rule_received_ms` must be non-negative integer.

### Group B: Conditional Checks (Business Rules)
- **Status-Dependent Measurements:**
  - If `status == "OK"`: `temperature_c` and `humidity_pct` are **required** to be non-null finite numbers.
  - If `status == "READ_ERROR"`: `temperature_c` and `humidity_pct` **must be null**.
- **Clock Quality-Dependent Timestamps:**
  - If `clock_quality == "SYNCED"`: `sample_ts` **must be non-null**, strictly ISO-8601 UTC ending in `Z`.
  - If `clock_quality == "UNSYNCED"`: `sample_ts` **must be null** to prevent epoch-1970 data corruption.
- **Source Configuration Consistency:**
  - `payload.power_profile == "simulated"` if and only if `inventory[device_id].source == "simulated"`.

### Group C: Optional Checks (Validated Strictly When Present)
- **Publish Timestamp:** If `publish_ts` is provided (not null), it must be a valid ISO-8601 UTC timestamp ending in `Z`.
- **Sample Timestamp:** If `sample_ts` is provided (not null), it must be a valid ISO-8601 UTC timestamp ending in `Z`. Timezone offsets (e.g., `+07:00`) are rejected.
- **Sensor Measurements:** If `temperature_c` or `humidity_pct` are present, values must be strictly finite floating-point numbers (`math.isfinite()`). Non-finite values (`NaN`, `Infinity`) or JSON format violations are rejected.

---

## 3. Storage Handoff for Member C

- **DynamoDB Table Key Schema:**
  - Partition Key (PK): `env#device_id` (String)
  - Sort Key (SK): `seq` (Number)
  - Deduplication: `sample_hash` (SHA-256 of canonical immutable fields)
  - Expiration: `expires_at` (TTL 30 days)

---
