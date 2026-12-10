# T5.3 · Alarms and runbook

- **task:** [T5.3](../../docs/tasks.md). Owner Bui Quang Nam Anh.
- **date (UTC):** 2026-12-10, 05:12–08:10
- **environment:** live AWS dev, ap-southeast-2.
- **code:** `infra/alarms.tf` (applied 05:12Z; `terraform plan` after the tests: "No changes"), runbook `docs/runbooks/alarms.md`, `scripts/smoke_publish.py` (unchanged).
- **status:** DONE, waiting for review. No email: alarms are watched in the CloudWatch console only (team decision).

## 1. Alarms

| Alarm | Metric | Condition |
|---|---|---|
| `cc-dev-esp32-no-fresh-sample` | `CC/dev Esp32CompleteMessages`: log metric filter `{ $.status = "COMPLETE" && $.device_id = "esp32-01" }` on the consumer log. The consumer writes this line only after DynamoDB and S3 are both written. The alarm uses the metric math `FILL(m, 0)` on it. | Sum < 1 for 3 × 60 s; a minute with no message counts as 0 |
| `cc-dev-consumer-retry` | `CC/dev ConsumerRetries`: log metric filter `{ $.status = "RETRY" }` | Sum ≥ 1 in 60 s |
| `cc-dev-queue-age` | `AWS/SQS ApproximateAgeOfOldestMessage`, queue `cc-dev-telemetry` | Max ≥ 300 s in 60 s |
| `cc-dev-dlq-not-empty` | `AWS/SQS ApproximateNumberOfMessagesVisible`, queue `cc-dev-telemetry-dlq` | Max > 0 in 60 s |

The consumer catches every exception and returns the message to SQS (`batchItemFailures`). The built-in Lambda `Errors` metric therefore stays 0 and cannot show consumer failures. That is why the RETRY log line is used instead.

## 2. Case 2: conflicting message (consumer-retry, then DLQ)

Fault: `python scripts/smoke_publish.py <endpoint> 1796874826 99`. This publishes `sim-001` seq 1796874826 with temperature 99.0. That key is already stored with 25.5.

| Time (UTC) | Event |
|---|---|
| 05:14:16 | Published; IoT Rule receive time 05:14:15.8 |
| 05:14:22, 05:15:16, 05:16:16, 05:17:16, 05:18:16 | 5 consumer log lines `"status":"RETRY","error":"Conflict"`, same message ID `98786184-…` (one per receive, 60 s visibility) |
| 05:15:57 | `cc-dev-consumer-retry` OK → **ALARM** (1 min 41 s after the fault) |
| ≈ 05:19:16 | Message moves to the DLQ after the 5th failed receive (not logged; visibility timeout ends) |
| 05:22:37 | `cc-dev-dlq-not-empty` OK → **ALARM** (about 3 min 20 s after the message entered the DLQ) |
| 05:25:57 | `cc-dev-consumer-retry` → OK (no more retries) |
| 06:24 | DLQ checked: 1 message, `client_id = sim-001`, seq 1796874826, temperature 99.0, i.e. the test message. The stored sample still has temperature 25.5 (not overwritten). |
| 06:25:36 | DLQ purged (runbook: bad message) |
| 06:28:37 | `cc-dev-dlq-not-empty` → OK |

## 3. Case 3: consumer stopped (queue-age)

Fault: the SQS → Lambda event source mapping is disabled, then one sample is published.

| Time (UTC) | Event |
|---|---|
| 06:25:56 | Mapping state `Disabled` |
| 06:27:03 | `sim-001` seq 1796884017 published; it stays in the queue |
| ≈ 06:32:03 | Oldest message reaches 300 s (threshold) |
| 06:34:53 | `cc-dev-queue-age` OK → **ALARM** (2 min 50 s after the threshold was reached; 7 min 50 s after the publish) |
| 06:35:06 | Mapping enabled again (runbook fix) |
| 06:35:14 | Sample stored in DynamoDB |
| 06:39:53 | `cc-dev-queue-age` → OK |

After the test, `terraform plan` showed no drift.

## 4. Case 1: real device stops sending (freshness)

Fault: the ESP32 (`esp32-01`, sending one sample per minute) is unplugged from power, then plugged in again.

| Time (UTC) | Event |
|---|---|
| 08:01:08 | Last stored sample before unplugging (seq 616). The next one was due about 08:02:08, so the board was unplugged between 08:01:08 and 08:02:08 |
| 08:01:30 | Alarm updated to use `FILL(m, 0)` (`terraform apply`, 1 resource changed); state OK |
| 08:05:42 | `cc-dev-esp32-no-fresh-sample` OK → **ALARM**: 3.5–4.5 min after the unplug. Reason: "3 datapoints [0.0 (08:04), 0.0 (08:03), 0.0 (08:02)] were less than the threshold" |
| 08:08:35 | Board plugged in again; first message received by IoT (seq 617, `UNSYNCED`, measured before NTP sync) |
| 08:08:42 | seq 617 stored; seq 618 (`SYNCED`) stored 08:08:43 |
| 08:09:42 | `cc-dev-esp32-no-fresh-sample` → **OK** (1 min after the first stored sample) |

No sample was lost: seq continues 616 → 617.

**Why `FILL(m, 0)`:** a log metric filter publishes nothing in a minute without a matching log line. Without `FILL`, CloudWatch looks back past the empty minutes to the last real datapoint before it treats them as missing. In an earlier trial this delayed the ALARM to about 8 minutes. With `FILL`, each empty minute is a 0, and 3 zeros trigger the alarm.

## 5. Detection times and limits

| Alarm | Fault → ALARM | Note |
|---|---|---|
| esp32-no-fresh-sample | 3.5–4.5 min | within the 5 min target |
| consumer-retry | 1 min 41 s | within the 5 min target |
| dlq-not-empty | 3 min 20 s after the message reached the DLQ | 8 min 21 s after the publish, because the message is first retried 5 times by design |
| queue-age | 2 min 50 s after the age threshold | the alarm can only fire after the message is 5 min old: 7 min 50 s after the consumer stopped taking messages |

- The SQS metrics arrive in CloudWatch with a delay of about 2–3 minutes, which explains most of the detection time.
- **No email or SNS.** The alarm state and history are only visible in the console, so nobody is notified unless someone looks.
- **The freshness alarm counts any stored `esp32-01` message.** It does not check the sample clock or the age (≤ 90 s). After an outage, resent old samples also return it to OK.
- The thresholds (3 periods, 300 s) are first choices from this test and are not tuned on a long run.
