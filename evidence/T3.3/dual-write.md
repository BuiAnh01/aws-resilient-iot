# T3.3 · Writing DynamoDB and S3 safely

- **task:** [T3.3](../../docs/tasks.md). Owner Ngo Duc Anh, reviewer Bui Quang Nam Anh.
- **code:** `cloud/storage.py`
- **status:** READY

DynamoDB and S3 cannot be written in one transaction, so each sample goes through three steps:

1. DynamoDB row with `complete = false`;
2. raw JSON object in S3;
3. `complete = true` and `stored_ts` in DynamoDB.

If the Lambda fails between two steps, SQS delivers the message again and the same steps finish the job. A row with `complete = false` therefore means "started, S3 not confirmed yet".

Test: a message with 6 samples where the S3 write of `seq` 3 fails once.

| Attempt | `seq` | DynamoDB | S3 | Outcome |
| --- | --- | --- | --- | --- |
| 1 | 1, 2 | `complete = true` | written | done |
| 1 | 3 | `complete = false` | missing | error, SQS retries the message |
| 1 | 4, 5, 6 | not written | not written | not reached |
| 2 | 1, 2 | already complete | already there | skipped, no new write |
| 2 | 3 | row found, same hash | written | `complete = true` |
| 2 | 4, 5, 6 | written | written | `complete = true` |

After attempt 2, all 6 rows are `complete = true` with 6 matching S3 objects. Tests: `tests/test_dual_write.py`, 1 test, OK. On AWS, every sample of the load runs was found complete in both stores ([T4.4](../T4.4/run.md)).
