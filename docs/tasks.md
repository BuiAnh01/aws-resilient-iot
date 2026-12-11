# Tasks

Each task has an ID such as T3.4. The folder `evidence/T3.4/` holds the record of that task, when one exists. Each member reviews the work of one other member:

| Member | Reviewed by |
| --- | --- |
| Tran Le Tuan Anh | Ngo Duc Anh |
| Ngo Duc Anh | Bui Quang Nam Anh |
| Bui Quang Nam Anh | Tran Le Tuan Anh |

An empty Record cell means the repository holds no record for that task.

## Tran Le Tuan Anh: device and load tests

| ID | Task | Record |
| --- | --- | --- |
| T0.1 | Bill of materials: ESP32 board, sensor, wiring, prices | |
| T1.1 | Sensor driver: one reading per minute, `OK` or `READ_ERROR`, warning after 3 errors in a row | `firmware/main/sensor.c` |
| T1.3 | `seq` that survives reboots, and a RAM queue of 20 samples | `firmware/main/sequence.c`, `firmware/main/queue.c` |
| T1.4 | Sending: batches of up to 6, delete only after the matching PUBACK, 20 s budget per cycle | `firmware/main/delivery.c` |
| T1.5 | Wi-Fi outage: no sample lost after the network returns | [T1.5](../evidence/T1.5/run.md) |
| T1.6 | Fixed-version bench run with start, end, downtime and coverage | |
| T1.9 | 100 cycles of 60 s, queue overflow, `seq` across a reboot | |
| T4.1 | 10 and 100 virtual devices, each with its own certificate and Thing | `simulator/`, `scripts/provision_sim.py` |
| T4.2 | Check account quotas and set load limits | `simulator/limits.py`, [T4.4](../evidence/T4.4/run.md) |
| T4.3 | Load runner with a `seq` checkpoint | `simulator/runner.py` |
| T4.4 | Six load runs: 10 and 100 devices, 3 runs each | [T4.4](../evidence/T4.4/run.md) |
| T6.1 | Tag a fixed firmware version for the bench runs | |
| T6.5 | Report and demo | |

## Ngo Duc Anh: transport and consumer

| ID | Task | Record |
| --- | --- | --- |
| T0.2 | AWS account: plan, region, credit | [T0.2](../evidence/T0.2/account-redacted.md) |
| T0.5 | Budget and billing access | |
| T1.2 | WiFi, NTP and MQTT over TLS on the ESP32 | `firmware/transport.c`, [T1.2](../evidence/T1.2/Tls.md) |
| T2.1 | Lambda consumer package, then the end-to-end pipeline and the local viewer | `cloud/`, [T2.1](../evidence/T2.1/consumer-artifact.md) |
| T2.2 | Payload schema and validator | `contracts/`, `cloud/validation.py` |
| T2.3 | Accept resends, reject conflicting content under the same `seq` | [T2.3](../evidence/T2.3/idempotency.md) |
| T2.4 | Retry only the failed SQS messages; DLQ after repeated failure | [T2.4](../evidence/T2.4/retry.md) |
| T2.5 | Failures before and after SQS: consumer stopped for 5 min, Rule permission removed | |
| T2.6 | Wrong store permission, then fix and redrive from the DLQ | |
| T3.1 | DynamoDB keys and the three queries | [T3.1](../evidence/T3.1/queries.md) |
| T3.2 | Raw S3 object and the sample hash | [T3.2](../evidence/T3.2/canonical.md) |
| T3.3 | Finish a half-done write to DynamoDB and S3 on retry | [T3.3](../evidence/T3.3/dual-write.md) |
| T5.2 | Structured JSON logs with 30-day retention | [T5.2](../evidence/T5.2/logs.md) |

## Bui Quang Nam Anh: infrastructure and analytics

| ID | Task | Record |
| --- | --- | --- |
| T0.3 | MFA on root, one login per member | |
| T0.4 | Try each AWS service once and check quotas | |
| T0.6 | Repository, CI, and the first real sample end to end | `.github/workflows/ci.yml` |
| T3.4 | Convert raw JSON to Parquet with Athena | [T3.4](../evidence/T3.4/run.md) |
| T3.5 | Compare DynamoDB, raw and Parquet; late data | [T3.5](../evidence/T3.5/run.md) |
| T3.6 | Time the three queries on each store | [T3.6](../evidence/T3.6/run.md) |
| T4.6 | Table and chart of the six load runs | [T4.6](../evidence/T4.6/run.md) |
| T5.1 | Terraform for dev, state handling | `infra/`, [T5.1](../evidence/T5.1/terraform-state.md) |
| T5.3 | CloudWatch alarms and runbook | `infra/alarms.tf`, [T5.3](../evidence/T5.3/run.md) |
| T5.4 | Clean clone, CI, rebuild of the whole stack | [T5.4](../evidence/T5.4/run.md) |
| T5.5 | Measured usage and monthly cost estimate | [T5.5](../evidence/T5.5/run.md) |
| T5.6 | Compare the bill with measured usage (done together with T5.5) | [T5.5](../evidence/T5.5/run.md) |
| T6.4 | Publish latency and sample age at storage | [T6.4](../evidence/T6.4/run.md) |
| T6.6 | Handoff: clean clone, evidence links, resource cleanup plan | |
