# Evidence T3.2@base: Canonical Raw Object & Invariant Fixtures

- **Task ID:** `T3.2@base`
- **Owner:** Member B
- **Reviewer:** Member C
- **Handoff To:** Member C (Analytical CTAS `T3.4@base` & Reconciliation `T3.5@base`), Member B (Idempotency `T2.3@base`)
- **Status:** `READY`

---

## 1. Canonical Serialization & Hash Invariance

To support idempotent ingestion, dual-store deduplication, and late-arriving data reconciliation, each sample is serialized into an immutable canonical byte sequence and hashed using SHA-256.

### Canonical Rules:
1. **Field Scope:** Exactly 7 immutable sample attributes are included:
   - `device_id` (String from trusted envelope / device context)
   - `seq` (String / uint64 representation)
   - `sample_ts` (ISO-8601 UTC ending in `Z` or `null`)
   - `clock_quality` (`"SYNCED"` or `"UNSYNCED"`)
   - `status` (`"OK"` or `"READ_ERROR"`)
   - `temperature_c` (Normalized decimal string or `null`)
   - `humidity_pct` (Normalized decimal string or `null`)
2. **Metadata Exclusion:** Ephemeral delivery metadata (`publish_ts`, `boot_id`, `rule_received_ms`, `sqs_message_id`) are strictly **excluded** from the canonical payload. Retransmissions across reboots or network retries produce identical hashes.
3. **Number Normalization:** Floating point numbers are normalized via `Decimal(str(val)).normalize()` to eliminate representation ambiguity (e.g., `28.5` and `28.50` yield the exact same canonical string `"28.5"`).
4. **Deterministic Formatting:** Sorted keys (`sort_keys=True`), minimal separators (` separators=(',', ':') `), and UTF-8 encoding.

---

## 2. Benchmark Test Fixtures (`contracts/canonical-cases.json`)

The test fixture dataset covers three operational edge cases:

| Scenario | Invariant Checked | Expected Result |
| :--- | :--- | :--- |
| **Case 1: Reboot & Retransmission** | Different `boot_id` and `publish_ts`, identical sample measurements. | `hash_attempt_1 == hash_attempt_2` (SHA-256 matches exactly). |
| **Case 2: Unsynced Clock** | `clock_quality == "UNSYNCED"`, `sample_ts == null`. | Canonical bytes contain `"sample_ts":null`, deterministic hash produced. |
| **Case 3: Sensor Read Error** | `status == "READ_ERROR"`, `temperature_c == null`, `humidity_pct == null`. | Canonical bytes contain explicit `null` fields, deterministic hash produced. |

---

## 3. Verification & Test Evidence

Unit tests in `tests/test_canonical.py` validate all invariance properties:

```text
Ran 5 tests in 0.002s

OK
```

### Verified Test Cases:
1. `test_reboot_and_retransmission_invariance`: Confirms hash remains identical across reboots and retransmissions.
2. `test_unsynced_clock_sample_hash`: Confirms valid canonical serialization when clock is uncalibrated.
3. `test_sensor_read_error_sample_hash`: Confirms valid canonical serialization during I2C sensor hardware faults.
4. `test_number_formatting_invariance`: Confirms trailing zero variations (e.g. `28.5` vs `28.50`) normalize to identical hashes.
5. `test_content_difference_changes_hash`: Confirms any measurement deviation alters the hash immediately.

---

## 4. Analytical Handoff for Member C (`T3.4@base` / `T3.5@base`)

Member C can verify raw object and Parquet record integrity by computing the SHA-256 hash over the sorted canonical columns in Athena:

```sql
-- Athena SQL canonical hash expression (equivalent to Python canonical_sample_bytes)
SELECT 
    device_id,
    seq,
    sha256(to_utf8(concat(
        '{"clock_quality":"', clock_quality, '",',
        '"device_id":"', device_id, '",',
        '"humidity_pct":', coalesce(cast(humidity_pct as varchar), 'null'), ',',
        '"sample_ts":', if(sample_ts is null, 'null', concat('"', sample_ts, '"')), ',',
        '"seq":"', seq, '",',
        '"status":"', status, '",',
        '"temperature_c":', coalesce(cast(temperature_c as varchar), 'null'), '}'
    ))) AS sample_hash
FROM raw_telemetry;
```
