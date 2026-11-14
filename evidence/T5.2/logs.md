# Evidence T5.2@base: Structured Logging & CloudWatch Handoff

- **Task ID:** `T5.2@base`
- **Owner:** Member B
- **Reviewer:** Member C
- **Handoff To:** Member C (`T5.3@base` CloudWatch Alarms & Metric Filters)
- **Status:** `READY`

---

## 1. Structured Logging Schema & Invariants

To enable automated metric extraction and alerting in AWS CloudWatch without expensive text parsing, the Lambda consumer (`cloud/consumer.py`) emits strictly single-line canonical JSON records.

### Event Schemas:

#### Success Event (`status = "COMPLETE"`):
Emitted when all samples within an SQS record are successfully committed to dual storage (DynamoDB + S3):
```json
{
  "env": "dev",
  "run_id": "run-01",
  "device_id": "esp32-01",
  "seq": ["101", "102"],
  "message_id": "97e682d3-3a7b-4bcf-9db6-7b43f9a74128",
  "status": "COMPLETE",
  "error": null
}
```

#### Failure Event (`status = "RETRY"`):
Emitted when an SQS record fails validation, payload parsing, or dual storage, isolating the error for CloudWatch alarm triggers:
```json
{
  "env": "dev",
  "message_id": "d41d8cd9-8f00-4b04-9800-998ecf8427e",
  "status": "RETRY",
  "error": "InvalidMessage"
}
```

---

## 2. Security & Cost Invariants (Verified)

1. **Zero Secret Leakage:** Logs strictly exclude passwords, tokens, certificates, private keys, or raw base64 payloads. Only non-sensitive metadata (`device_id`, `run_id`, `seq`, `message_id`) are logged.
2. **Payload Summarization:** Measurements (temperatures, humidities) and raw wire bytes are omitted to prevent CloudWatch ingestion cost bloat. The list of sequence numbers is summarized as an array of identifiers.
3. **Log Retention:** Target log group retention is bounded at **30 days** in Terraform.
4. **Deterministic Single-Line JSON:** Formatted with `separators=(',', ':')` so that each log statement occupies exactly one CloudWatch event line.

---

## 3. Unit Test Verification Evidence

Unit tests in `tests/test_logs.py` validate the logging structure:

```text
Ran 2 tests in 0.001s

OK
```

### Verified Scenarios:
1. `test_success_log_structure`: Verifies presence of all required fields (`env`, `run_id`, `device_id`, `seq`, `COMPLETE`), and confirms that no raw base64 or credential keys exist in the emitted string.
2. `test_failure_log_structure`: Verifies error logging structure (`status: RETRY`, error class identifier) when an unprovisioned or malformed payload is intercepted.

---

## 4. CloudWatch Metric Filter Handoff for Member C (`T5.3@base`)

Member C can define CloudWatch Metric Filters in Terraform (`infra/modules/monitoring/main.tf`) directly matching these JSON schemas:

### Metric Filter 1: Consumer Errors (Triggers Alarm)
- **Filter Pattern:**
  ```text
  { $.status = "RETRY" }
  ```
- **Metric Name:** `ConsumerRetryErrors`
- **Metric Value:** `1`

### Metric Filter 2: Successful Sample Ingestions
- **Filter Pattern:**
  ```text
  { $.status = "COMPLETE" }
  ```
- **Metric Name:** `ConsumerSuccessfulMessages`
- **Metric Value:** `1`

### Metric Filter 3: Unhandled Fatal Errors
- **Filter Pattern:**
  ```text
  { $.error = "Conflict" }
  ```
- **Metric Name:** `DataConflictErrors`
- **Metric Value:** `1`
