# Evidence T2.1@code: Lambda Consumer Artifact

- **schema_version:** 1
- **producer_task:** T2.1@code
- **producer:** Member B
- **reviewer:** Member C
- **artifact_path:** dist/consumer.zip
- **artifact_sha256:** 39629F345DF59004C1311E58E185A98F77332C2B7D2A3431DF56D5D23DA9D657
- **runtime:** python3.11
- **architecture:** x86_64
- **handler:** cloud.consumer.lambda_handler
- **dependency_lock:** requirements.txt (Linux x86_64 wheels)
- **inventory_reference:** .local/inventory.json (sim-001 [simulated], esp32-01 [real])
- **status:** READY
- **known_blockers:** Offline packaging and local simulation completed successfully. Live cloud deployment and IAM execution permissions will be verified during Member C's Terraform task (T5.1).

---

## 1. Package Specification

The packaged ZIP artifact (`dist/consumer.zip`) bundles all necessary modules, contracts, configuration, and binary Linux wheels required for Serverless AWS Lambda execution:

* **Lambda Entry Point:** `cloud.consumer.lambda_handler`
* **Internal Modules:**
  * `cloud/validation.py`: Zero-trust input sanitization, JSON Schema Draft 2020-12 validation, identity matching, and strict timestamp verification.
  * `cloud/canonical.py`: Number normalization and canonical SHA-256 calculation for deduplication and idempotency.
  * `cloud/storage.py`: Dual-store persistence protocol (DynamoDB intent + Raw S3 JSON) with `MemoryStore` (local mock) and `AwsStore` (production SDK).
  * `cloud/consumer.py`: SQS batch processor with partial batch failure isolation (`batchItemFailures`) and structured CloudWatch logging.
* **Contracts & Schemas:**
  * `contracts/telemetry-v1.schema.json`
* **Device Inventory:**
  * `config/inventory.json` (Sanitized whitelist containing reviewed non-secret device metadata).
* **Vendor Dependencies:**
  * `boto3==1.43.114`
  * `jsonschema==4.26.0` (including `attrs`, `rpds-py`, `referencing`, and `jsonschema-specifications` for `manylinux2014_x86_64`).

---

## 2. Invariant & Contract Verification Summary

All technical criteria and reviewer review points have been addressed and validated offline:

1. **Strict Payload & Envelope Size Bounds:**
   * Outer SQS body strictly bounded to $\le 16\text{ KiB}$.
   * Decoded raw UTF-8 telemetry JSON strictly enforced $< 2048\text{ bytes}$.
2. **Sequence Number Integrity:**
   * Sequence numbers validated against numerical ceiling: $0 \le \text{seq} \le 2^{64}-1$ (`18446744073709551615`).
   * Intra-packet duplicate sequence numbers are rejected immediately via set tracking.
3. **Strict ISO-8601 UTC Timestamps:**
   * Validator configured with `Draft202012Validator(SCHEMA, format_checker=FormatChecker())`.
   * All timestamps (`sample_ts`, `publish_ts`) must conform to ISO-8601 and end with trailing `Z` (`00:00` UTC offset). Malformed strings (e.g., `"abcZ"` or local timezone offsets like `+07:00`) are rejected.
4. **Zero-Trust Identity Cross-Check:**
   * Strict equality enforced: `envelope.client_id == payload.device_id == inventory.device_id`.
   * Topic pattern validation: `cc/{env}/{device_id}/telemetry`.
   * Source power profile consistency check: `simulated` vs `real` (`P0`).
5. **Partial Batch Failure Isolation:**
   * Lambda isolates per-record processing within a try-except block.
   * Failed messages append their `messageId` to `batchItemFailures`, ensuring SQS retries only erroneous records while acknowledging successful items.
6. **Dual-Store Resilience Protocol:**
   * Step 1: Write intent to DynamoDB with `complete = False` and conditional check `attribute_not_exists(pk) AND attribute_not_exists(seq)`.
   * Step 2: Upload raw JSON object to S3 with `IfNoneMatch="*"`.
   * Step 3: Update DynamoDB to `complete = True` conditional on matching `sample_hash`.
   * Retries on partial failures verify S3 upload completion prior to updating DynamoDB, preventing orphaned records.

---

## 3. Terraform Handoff Interface for Member C (T5.1)

Member C can incorporate this artifact directly into Terraform using:

```hcl
resource "aws_lambda_function" "telemetry_consumer" {
  filename         = "${path.module}/../../dist/consumer.zip"
  source_code_hash = filebase64sha256("${path.module}/../../dist/consumer.zip")
  function_name    = "cc-${var.env}-telemetry-consumer"
  role             = aws_iam_role.consumer_lambda.arn
  handler          = "cloud.consumer.lambda_handler"
  runtime          = "python3.11"
  architectures    = ["x86_64"]
  timeout          = 10
  memory_size      = 256

  environment {
    variables = {
      APP_ENV                = var.env
      DEVICE_INVENTORY_PATH  = "config/inventory.json"
      DDB_TABLE              = aws_dynamodb_table.telemetry.name
      RAW_BUCKET             = aws_s3_bucket.raw.bucket
    }
  }
}
```
