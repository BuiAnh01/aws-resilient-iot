# Runbook: dev alarms

Four CloudWatch alarms watch the dev pipeline. They are defined in `infra/alarms.tf`. There is no email or SNS: check the state in the AWS console under **CloudWatch → Alarms** (region ap-southeast-2). Click an alarm to see its graph and its **History** tab.

Commands below use the AWS CLI with credentials for the dev account, for example `$env:AWS_PROFILE = "<profile>"` in PowerShell.

## cc-dev-esp32-no-fresh-sample

- **Meaning:** no message from `esp32-01` was stored in both DynamoDB and S3 for 3 one-minute periods in a row. A minute with no data counts as a violation.
- **Check:**
  1. Is the board powered, and are its LEDs or serial log alive?
  2. Does the WiFi hotspot have internet? The firmware waits for NTP time before it opens TLS.
  3. Is the consumer running? Check the other alarms, especially `cc-dev-queue-age`.
- **Fix:** restore power or network. The board resends its stored samples. The alarm returns to OK after the first stored message.
- **Note:** samples resent after an outage also count as fresh. The alarm checks that the board delivers, not how old each sample is.

## cc-dev-consumer-retry

- **Meaning:** the consumer Lambda failed at least one message in the last minute. The message goes back to the queue and is retried, at most 5 receives, then it moves to the DLQ.
- **Check:** CloudWatch Logs, log group `/aws/lambda/cc-dev-telemetry-consumer`, filter `{ $.status = "RETRY" }`. The `error` field gives the reason:
  - `Conflict`: same device + seq with different content.
  - Validation error: the message does not match the schema or the device inventory.
  - Timeout or AWS error: DynamoDB or S3 could not be written.
- **Fix:**
  - `Conflict` or invalid message: the message is wrong. Let it go to the DLQ and handle it there (see below).
  - AWS errors: check the DynamoDB and S3 service health and the Lambda role permissions. Retries finish the write once the cause is gone.

## cc-dev-queue-age

- **Meaning:** the oldest message in queue `cc-dev-telemetry` has waited 5 minutes or more. The consumer is not taking messages.
- **Check:**
  1. Is the SQS trigger of the Lambda enabled?
     ```
     aws lambda list-event-source-mappings --function-name cc-dev-telemetry-consumer --query "EventSourceMappings[].State"
     ```
  2. Do Lambda errors or throttles appear in CloudWatch metrics?
- **Fix:** enable the trigger (`aws lambda update-event-source-mapping --uuid <uuid> --enabled`), or fix the Lambda error. Then run `terraform plan` in `infra/` to confirm there is no drift. The alarm returns to OK when the queue drains.

## cc-dev-dlq-not-empty

- **Meaning:** at least one message failed 5 times and is now in `cc-dev-telemetry-dlq`.
- **Check:** read the message without removing it:
  ```
  aws sqs receive-message --queue-url <dlq-url> --visibility-timeout 0
  ```
  `payload_b64` is the original MQTT payload. Note `client_id`, `seq` and the error found in the consumer log.
- **Fix:**
  - Bad message (conflict, invalid): record it in the evidence or incident note, then remove it (`aws sqs purge-queue --queue-url <dlq-url>` or delete the single message).
  - Message that failed for a temporary reason: after the cause is fixed, move it back with SQS **Start DLQ redrive** in the console. Check that DynamoDB and S3 have the sample afterwards (`scripts/reconcile.py` or `analytics/compare.py`).
- The DLQ keeps messages for 14 days.
