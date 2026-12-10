# T2.3 · Resends and conflicts

- **task:** [T2.3](../../docs/tasks.md). Owner Ngo Duc Anh, reviewer Bui Quang Nam Anh.
- **code:** `cloud/storage.py`, `cloud/canonical.py`
- **status:** READY

MQTT QoS 1 and SQS both deliver at least once, so the consumer will see the same sample more than once. It tells a resend from a conflict by the sample hash ([T3.2](../T3.2/canonical.md)):

1. Put the DynamoDB row with `complete = false`, only if `(pk, seq)` does not exist yet (`attribute_not_exists(pk) AND attribute_not_exists(seq)`).
2. If the row exists, read it with a consistent read. The same `sample_hash` means a resend: continue. A different hash means the same `seq` now carries other values: raise `Conflict`, so the message is retried and ends in the DLQ.
3. Put the raw object in S3 with `IfNoneMatch="*"`, then set `complete = true` only if `sample_hash` matches and `complete` is still false.

| Case | Input | Expected | Result |
| --- | --- | --- | --- |
| First arrival | New `(pk, seq)` | Row, S3 object, `complete = true` | PASS |
| Resend | Same values, new `boot_id` and `publish_ts` | No second copy, no error | PASS |
| Conflict | Same `(pk, seq)`, different `temperature_c` | `Conflict` raised | PASS |

Tests: `tests/test_idempotency.py`, 3 tests, OK.
