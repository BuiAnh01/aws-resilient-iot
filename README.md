# Resilient IoT Telemetry on AWS

An ESP32 reads temperature and humidity once a minute and sends each sample over MQTT/TLS to AWS. A serverless pipeline stores every sample exactly once in DynamoDB and S3, even when the network drops, the device resends, or a write fails halfway. This is the core of a CO3141 Cloud Computing course project by Tran Le Tuan Anh, Ngo Duc Anh and Bui Quang Nam Anh. [`docs/tasks.md`](docs/tasks.md) lists who did which task.

## How a sample travels

```mermaid
flowchart LR
    ESP[ESP32 + SHT40] -->|MQTT over TLS, QoS 1| IoT[AWS IoT Core]
    IoT --> Rule[IoT Rule]
    Rule --> Queue[SQS + DLQ]
    Queue --> Consumer[Lambda consumer]
    Consumer --> DDB[DynamoDB]
    Consumer --> Raw[S3 raw JSON]
    DDB --> Dashboard["Local dashboard (terminal)"]
    Raw -->|Athena CTAS, by hand| Parquet[S3 Parquet]
```

1. The ESP32 gives each sample a sequence number (`seq`) saved in flash, so a reboot never reuses a number. Unsent samples wait in a RAM queue of 20 and go out in batches of up to 6.
2. A sample leaves the queue only after the broker acknowledges that exact packet (PUBACK).
3. The IoT Rule adds the sender's client ID and topic to the message and puts it on SQS.
4. The Lambda checks the payload against `contracts/telemetry-v1.schema.json` and the device list. It writes DynamoDB first (`complete = false`), then the raw JSON to S3, then marks the row `complete = true`.
5. A resent sample with the same content is accepted without a second copy. Different content under an existing `(device, seq)` is a conflict: the message is retried and ends in the DLQ.

The ESP32 runs on USB power and keeps unsent samples in RAM only, so a power cut loses them.

## Repository layout

| Path | Contents |
| --- | --- |
| [`firmware/`](firmware/README.md) | ESP32 application (ESP-IDF, built with PlatformIO) |
| [`cloud/`](cloud/README.md) | Lambda consumer and the local terminal dashboard |
| [`contracts/`](contracts/README.md) | Payload schema and sample type shared by firmware and cloud |
| [`infra/`](infra/README.md) | Terraform for IoT Core, SQS, Lambda, DynamoDB, S3 and alarms |
| [`simulator/`](simulator/README.md) | Load runner for 10 and 100 virtual devices |
| [`analytics/`](analytics/README.md) | Parquet conversion, store comparison, query timing |
| [`scripts/`](scripts/README.md) | Lambda build, smoke test, provisioning, reconciliation, load summary |
| [`tests/`](tests/README.md) | Tests that run without AWS or a board |
| [`docs/`](docs/README.md) | Task list and alarm runbook |
| [`evidence/`](evidence/README.md) | Records of the tests on real hardware and AWS |

## Run it

You need Python 3.11, Terraform 1.17, `gcc`, an AWS account and, for the device, an ESP32 DevKit V1 with an SHT40 sensor. Python packages and PlatformIO are pinned in `requirements.txt` and `requirements-dev.txt`, the Terraform providers in `infra/.terraform.lock.hcl`. Run commands from the repository root.

1. Install the packages and run the tests:

   ```bash
   python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -r requirements-dev.txt
   python -m unittest discover -s tests
   ```

2. Build the Lambda zip and deploy the dev stack, following [`infra/README.md`](infra/README.md). It also covers the device certificates and a smoke test that sends one sample.
3. Flash the ESP32, following [`firmware/README.md`](firmware/README.md).
4. Open the local dashboard in a terminal. It shows the 10 latest samples and refreshes every 10 s:

   ```bash
   python -m cloud.viewer --table cc-dev-telemetry --device esp32-01
   ```

When you finish, run `terraform destroy` in the same workspace (see `infra/README.md`).

## Results

Measured on the dev stack in December 2026. The task IDs link to the full records.

| Check | Result |
| --- | --- |
| Publish to IoT Rule latency ([T6.4](evidence/T6.4/run.md)) | p95 1.80 s; the team's target was ≤ 5 s |
| Sample age when stored ([T6.4](evidence/T6.4/run.md)) | p95 8.0 s; target ≤ 90 s |
| Load, 10 and 100 virtual devices, 3 runs each ([T4.4](evidence/T4.4/run.md), [T4.6](evidence/T4.6/run.md)) | all 1,650 samples found in both stores with the same hash; PUBACK p95 about 230 ms at both sizes |
| DynamoDB, S3 raw and Parquet ([T3.5](evidence/T3.5/run.md), [T3.6](evidence/T3.6/run.md)) | same keys and hashes in all three; Parquet queries scan about 80 times fewer bytes than raw JSON |
| Alarms ([T5.3](evidence/T5.3/run.md)) | 4 alarms, each set off by a real fault and back to OK |
| Rebuild from a clean clone ([T5.4](evidence/T5.4/run.md)) | whole stack in about 4 minutes of commands |
| Cost ([T5.5](evidence/T5.5/run.md)) | about 1.09 USD per month for one ESP32, before credits |

[`evidence/README.md`](evidence/README.md) lists every record, failed runs included.
