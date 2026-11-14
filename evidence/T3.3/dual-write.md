# Evidence T3.3@base: Dual-Store Partial Failure & Retry Recovery

- **Task ID:** `T3.3@base`
- **Owner:** Member B
- **Reviewer:** Member C
- **Handoff To:** Member C (`T3.4@base` Parquet/Athena CTAS & `T5.3@base` CloudWatch Alarms), Member A (`T1.5@base` WiFi Drain Verification)
- **Status:** `READY`

---

## 1. Dual-Store Invariant & Failure Modes

The ingestion pipeline enforces dual persistence for all accepted telemetry samples across two storage tiers:
1. **DynamoDB (Hot Time-Series Store):** High-speed indexing by `(pk, seq)` for live monitoring, query ranges, and state tracking.
2. **S3 Raw (Cold Immutable Lake):** Canonical raw JSON objects under partitioned prefixes (`raw/env={env}/source={source}/run_id={run_id}/device_id={device}/seq={seq}.json`) for batch CTAS, Parquet translation, and historical auditing.

### Sequential Two-Phase Protocol:
```
[SQS Message Received]
         │
         ▼
[Step 1: DynamoDB Intent] ──(New Sample)──► Write item with complete = False
         │                                   (Key: pk, seq, sample_hash, expires_at)
         ▼
[Step 2: S3 Raw PutObject] ───────────────► Put JSON with IfNoneMatch="*"
         │
         ▼
[Step 3: DynamoDB Mark Complete] ─────────► UpdateItem SET complete = True, stored_ts = now
```

---

## 2. Partial Failure & Mid-Stream Recovery Scenario

When a multi-sample batch (e.g. 6 samples accumulated during network backoff) experiences a mid-batch network or S3 transient outage, the system recovers deterministically:

| Processing Phase | Sample Range | System State in DynamoDB | System State in S3 | Outcome |
| :--- | :--- | :--- | :--- | :--- |
| **Attempt 1 (Initial Run)** | `seq=1, 2` | `complete = True` | Object uploaded | Succeeded. |
| **Attempt 1 (Failure at seq=3)** | `seq=3` | `complete = False` (Intent recorded) | Object missing (Timeout) | Exception raised; SQS initiates message redelivery. |
| **Attempt 1 (Unprocessed)** | `seq=4, 5, 6` | Not written | Not written | Processing halted. |
| **Attempt 2 (SQS Retry)** | `seq=1, 2` | `complete = True` detected | Verified existing | Idempotently bypassed (`first_completion = False`). |
| **Attempt 2 (Mid-Stream Fix)** | `seq=3` | Intent recognized, hash matches | Upload completed | DynamoDB marked `complete = True`. |
| **Attempt 2 (Remaining)** | `seq=4, 5, 6` | Intent written, `complete = True` | Objects uploaded | Full batch completed. |

---

## 3. Verification & Test Evidence

The recovery sequence is validated offline in `tests/test_dual_write.py` using `FaultyMemoryStore`:

```text
Ran 1 test in 0.001s

OK
```

### Verified Properties:
1. **Intent Retention Across Crashes:** If S3 fails during `seq=3`, the existing intent on DynamoDB remains with `complete=False`.
2. **No Duplicate S3 Writes:** Already completed samples (`seq=1, 2`) are recognized via `complete=True` and skipped without redundant writes.
3. **Mid-Stream Resumption:** The retry successfully uploads the missing S3 object for `seq=3`, transitions `complete` to `True`, and continues through `seq=4, 5, 6`.
4. **Final Consistency:** Exactly 6 rows exist in DynamoDB with `complete=True`, and exactly 6 matching JSON objects exist in S3.

---

## 4. Handoff for Member C (`T3.4@base` / Athena CTAS)

Member C can verify closed runs by querying the DynamoDB table for `complete = True` and checking that all keys map 1:1 to S3 objects before triggering the Athena Parquet CTAS query:

```sql
-- Consistency verification query in Athena:
SELECT count(seq) AS total_s3_raw_samples
FROM raw_telemetry
WHERE env = 'dev' AND run_id = 'run-01';
-- Must match count of items with complete=True in DynamoDB for dev#esp32-01
```
