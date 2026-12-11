# T2.4 · Retry and DLQ per SQS message

- **task:** [T2.4](../../docs/tasks.md). Owner Ngo Duc Anh, reviewer Bui Quang Nam Anh.
- **code:** `cloud/consumer.py`; queue settings in `infra/pipeline.tf`
- **status:** READY

The Lambda receives up to 10 SQS messages per call. Without per-message reporting, one bad message would make SQS retry the whole batch. The consumer catches the error of each message, returns the failed IDs in `batchItemFailures`, and the event source mapping has `ReportBatchItemFailures` on. SQS then deletes the good messages and retries only the failed ones. After 5 receives a message moves to the DLQ.

| Case | Input | Expected | Result |
| --- | --- | --- | --- |
| All valid | 3 valid messages | `batchItemFailures` empty, all stored | PASS |
| Bad message in the middle | good, bad, good | Only the bad message ID returned; both good ones stored | PASS |
| Bad message not stored | Payload missing required fields | Nothing written; log line with `status: RETRY` | PASS |

Tests: `tests/test_retry_dlq.py`, 1 test, OK. The DLQ path on AWS is shown in [T5.3](../T5.3/run.md).
