# Evidence T2.4@base: Partial Batch Failure Isolation & DLQ Routing

- **Task ID:** `T2.4@base`
- **Owner:** Member B
- **Reviewer:** Member C
- **Handoff To:** Member C (`T5.1@base` SQS/DLQ Infrastructure & `T5.3@base` Alarms), Member A (`T4.4@base` Load Testing)
- **Status:** `READY`

---

## 1. Batch Failure Isolation Architecture

AWS Lambda processes messages from SQS in batches (up to 10 messages per invocation). Under standard FIFO/Standard queues without partial reporting, a single bad message causes the entire batch to fail and be retried, causing head-of-line blocking and unnecessary duplicate re-processing of valid messages.

To solve this, the Lambda consumer (`cloud/consumer.py`) implements **Partial Batch Failure Reporting** using `ReportBatchItemFailures`:

```
                 [ SQS Event: Batch of 3 Records ]
                 │   ├── msg-001: Valid Payload
                 │   ├── msg-002: Malformed Payload (e.g. Invalid JSON/Schema)
                 │   └── msg-003: Valid Payload
                 │
                 ▼
         [ Lambda Consumer ]
         ├── Process msg-001  ──► Saved to DynamoDB + S3 (ACK)
         ├── Process msg-002  ──► Exception caught ──► Added to batchItemFailures
         └── Process msg-003  ──► Saved to DynamoDB + S3 (ACK)
                 │
                 ▼
[ Lambda Return: {"batchItemFailures": [{"itemIdentifier": "msg-002"}]} ]
                 │
                 ▼
[ SQS Behavior ]:
  - msg-001 & msg-003 are deleted from the queue.
  - msg-002 remains visible for redelivery / DLQ routing after maxReceiveCount.
```

---

## 2. Invariant & Edge Case Verification

| Scenario | Input Event | Expected Outcome | Observed Result | Verdict |
| :--- | :--- | :--- | :--- | :---: |
| **All Messages Valid** | 3 valid records in batch. | `batchItemFailures` is empty `[]`. All records persisted. | All saved to DynamoDB + S3. | **PASS** |
| **Mid-Batch Failure** | `[Good (msg-001), Bad (msg-002), Good (msg-003)]`. | Only `msg-002` returned in `batchItemFailures`. Valid records before and after are committed. | `batchItemFailures: [{"itemIdentifier": "msg-002"}]`. | **PASS** |
| **Corrupted Payload Isolation** | Bad record lacks required fields (`boot_id`, corrupted status). | Dropped before store write; structured log emitted with `status: RETRY`. | Bad seq not written to store; log captured. | **PASS** |

---

## 3. Unit Test Evidence

Unit tests in `tests/test_retry_dlq.py` validate partial failure isolation:

```text
Ran 1 test in 0.002s

OK
```

### Verified Test Properties:
1. `test_partial_batch_failure_isolation`:
   - Validates that `batchItemFailures` isolates strictly the erroneous message identifier (`msg-002`).
   - Validates that `msg-001` (`seq: 10`) and `msg-003` (`seq: 12`) are committed to dual storage with `complete=True`.
   - Confirms that the invalid payload (`seq: 11`) is never inserted into storage.
   - Verifies structured logs reflect `COMPLETE` for valid items and `RETRY` (with error class `InvalidMessage`) for the corrupted item.

---

## 4. Terraform SQS & DLQ Configuration Handoff for Member C (`T5.1@base`)

Member C must configure the Lambda SQS Event Source Mapping with `ReportBatchItemFailures` enabled:

```hcl
resource "aws_lambda_event_source_mapping" "sqs_trigger" {
  event_source_arn                   = aws_sqs_queue.ingestion_queue.arn
  function_name                      = aws_lambda_function.consumer.arn
  batch_size                         = 10
  maximum_batching_window_in_seconds = 5
  function_response_types            = ["ReportBatchItemFailures"]
}

resource "aws_sqs_queue" "ingestion_dlq" {
  name                      = "${var.environment}-telemetry-dlq"
  message_retention_seconds = 1209600 # 14 days
}

resource "aws_sqs_queue" "ingestion_queue" {
  name                      = "${var.environment}-telemetry-queue"
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.ingestion_dlq.arn
    maxReceiveCount     = 3
  })
}
```
