# Evidence T2.3@base: Idempotency & Conflict Handling

- **Task ID:** `T2.3@base`
- **Owner:** Member B
- **Reviewer:** Member C
- **Handoff To:** Member B (`T3.3@base` Dual-Store Persistence), Member C (`T5.1@base` Infrastructure)
- **Status:** `READY`

---

## 1. Idempotency Architecture & Conflict Invariants

In an IoT pipeline operating over MQTT QoS 1 and SQS at-least-once delivery, duplicate packets and retransmissions are normal occurrences. The persistence layer in `cloud/storage.py` implements a zero-trust, deterministic deduplication protocol.

### 3-Step Dual-Store Protocol:
1. **Ensure Intent (DynamoDB):**
   - Atomically attempts to insert the row with `complete = False` using condition:
     ```text
     attribute_not_exists(pk) AND attribute_not_exists(seq)
     ```
   - If insertion succeeds: this is the **first arrival** of the sample.
   - If `ConditionalCheckFailedException` occurs: an intent or completed record already exists for this `(pk, seq)`. The existing record is read with consistent read (`ConsistentRead=True`).
2. **Conflict vs. Retransmission Check:**
   - **Same Hash Retransmission:** If `existing.sample_hash == candidate.sample_hash`, the packet is a legitimate retransmission (e.g. from network retry, reboot, or broker redelivery). Processing proceeds idempotently.
   - **Different Hash Conflict:** If `existing.sample_hash != candidate.sample_hash`, the business key `(pk, seq)` has been reused with altered measurement data. The consumer raises `Conflict("reused with different hash")` and isolates the message for DLQ inspection.
3. **Ensure Raw S3 & Mark Complete:**
   - Put raw JSON object to S3 with `IfNoneMatch="*"`.
   - Update DynamoDB item: `SET complete = true` with condition `sample_hash = :h AND complete = false`.

---

## 2. Invariant Verification Scenarios

| Scenario | Incoming Event State | Expected System Behavior | Verified Result |
| :--- | :--- | :--- | :---: |
| **Case 1: First Arrival** | Fresh `(pk, seq)` unseen in DynamoDB. | Intent created, raw object uploaded to S3, `complete = true`. Returns `first_completion = True`. | **PASS** |
| **Case 2: Same-Hash Retransmission** | Duplicate packet with new `boot_id` and later `publish_ts`, but identical sensor measurements. | Intent recognized, duplicate S3 overwrite prevented, returns `first_completion = False`. No error raised. | **PASS** |
| **Case 3: Conflicting Payload** | Reused `(pk, seq)` with altered `temperature_c` or `humidity_pct`. | Hash mismatch detected against stored intent. Raises `Conflict` error immediately. | **PASS** |

---

## 3. Unit Test Evidence

Unit tests in `tests/test_idempotency.py` validate all three scenarios against `MemoryStore`:

```text
Ran 3 tests in 0.001s

OK
```

### Verified Test Cases:
1. `test_first_write_success`: Verifies initial write lifecycle and dual-store completion flag.
2. `test_same_hash_retransmission_idempotent`: Confirms retransmissions with differing delivery metadata produce no side effects and maintain idempotency.
3. `test_different_hash_conflict_rejected`: Confirms data alteration under the same sequence number is strictly rejected with a `Conflict` exception.

---

## 4. Production DynamoDB & S3 Handoff

- **Conditional Expressions in DynamoDB:**
  - PutItem: `attribute_not_exists(pk) AND attribute_not_exists(seq)`
  - UpdateItem: `sample_hash = :h AND complete = :no`
- **S3 Object Immutability:**
  - Key format: `raw/env={env}/source={source}/run_id={run_id}/device_id={device}/seq={seq}.json`
  - Headers: `IfNoneMatch="*"`, `ServerSideEncryption="AES256"`.
