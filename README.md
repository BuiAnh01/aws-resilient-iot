# Resilient IoT Telemetry on AWS

A Cloud Computing course project (CO3141) that collects sensor readings from an ESP32 and processes them through an AWS telemetry pipeline.

The project examines how intermittent connectivity, repeated messages, and partial storage failures affect sensor data. The goal is to build the pipeline, reproduce these failure cases, and check the stored records against the samples originally produced.

**Status:** initial repository structure and component documentation are in place. Application code, deployment configuration, and test results are not yet available. The architecture and scope below describe the planned implementation.

## Problem

A sensor can continue taking readings while its network connection is unavailable. After reconnecting, it may send a reading more than once. A cloud consumer can also fail after writing to one storage service but before completing another.

These situations raise three questions:

- How can the system distinguish a new sample from another attempt to send an existing one?
- How can processing recover without creating duplicate records or leaving one store incomplete?
- How can the team demonstrate which samples were produced, received, and stored?

The project addresses these questions through buffering, persistent sample identifiers, validation, retry handling, and reconciliation against a source ledger.

## Planned Architecture

```mermaid
flowchart LR
    ESP[ESP32 + sensor] -->|MQTT over TLS| IoT[AWS IoT Core]
    IoT --> Rule[IoT Rule]
    Rule --> Queue[Amazon SQS]
    Queue --> Consumer[AWS Lambda consumer]
    Consumer --> DDB[DynamoDB]
    Consumer --> Raw[S3 raw data]
    DDB --> Viewer[Local text viewer]
    Raw -->|Manual Athena CTAS| Parquet[S3 Parquet data]
    Parquet --> Athena[Athena queries]
```

SQS separates message ingestion from consumer processing. The consumer will validate each payload, identify repeated or conflicting samples, and complete storage in DynamoDB and S3 before reporting success.

DynamoDB will support recent-sample access for the local viewer. S3 will retain raw samples for reconciliation and conversion to Parquet. Query comparisons will use the same closed dataset so differences in results, runtime, and resource usage can be examined.

Writes to DynamoDB and S3 are separate operations. Recovering from a failure between them is part of the project rather than an assumption of the architecture.

## Scope

The current scope is the core implementation, referred to as Tier 0 in the internal specification.

| Area | Planned work |
| --- | --- |
| Device | One USB-powered ESP32 with a real sensor, one sample per minute, persistent sequence numbers, and a bounded RAM queue |
| Communication | MQTT/TLS, device-specific identities, reconnect behavior, and buffered retransmission |
| Processing | Payload validation, duplicate/conflict handling, retries, a dead-letter queue, and recovery from partial writes |
| Storage and access | DynamoDB, S3 raw data, Parquet conversion, Athena queries, and a local text viewer |
| Operations | Terraform, CI, structured logs, alarms, cost tracking, and a repeatable development deployment |
| Evaluation | Controlled fault tests, load runs with 10 and 100 virtual identities, and source-to-storage reconciliation |

Battery operation, deep sleep, power-loss-persistent sample buffering, off-site endurance runs, and a 1,000-source workload are outside the current scope. RAM buffering does not preserve pending samples after power loss; sequence numbers must still remain unique across reboots.

## Repository Structure

| Directory | Contents |
| --- | --- |
| [firmware/](firmware/README.md) | Sensor acquisition, sample identifiers, buffering, and the device application |
| [cloud/](cloud/README.md) | Transport, data contracts, consumer logic, storage integration, and the local viewer |
| [infra/](infra/README.md) | Infrastructure, access configuration, CI, and operational tooling |
| [analytics/](analytics/README.md) | Reconciliation, SQL queries, Parquet conversion, and benchmarks |
| [simulator/](simulator/README.md) | Virtual sources and the bounded load-test runner |
| [tests/](tests/README.md) | Component and integration tests |
| [evidence/](evidence/README.md) | Run records, original measurements, logs, and verification results |

## Build and Run

There is no runnable application or deployable infrastructure in this version yet.

The implementation is expected to require an ESP32 development environment, Python tooling, Terraform, and access to the AWS services shown above. Exact versions, configuration inputs, and commands will be added after they have been selected and tested.

The documented execution sequence will cover:

1. Installing the selected tools and project dependencies.
2. Configuring local credentials and device settings outside Git.
3. Building and flashing the firmware.
4. Deploying the development infrastructure and consumer.
5. Sending a real sample and opening the local viewer.
6. Running checks and removing development resources when finished.

## Testing and Results

No hardware, live AWS, or performance results have been recorded yet. Planned checks include:

| Check | Evidence to record |
| --- | --- |
| Ten-minute WiFi outage | Source ledger, queue behavior, recovery logs, and final stored samples |
| Repeated or conflicting samples | Sample keys, immutable-content comparison, and consumer outcomes |
| Failure between storage writes | Failure point, retry behavior, and matching final records in both stores |
| Invalid credentials or permissions | Rejected operations and successful operation after recovery |
| Load with 10 and 100 identities | Run manifests, actual connections, rates, resource usage, and reconciliation |
| Equivalent storage queries | Matching results, repeated timings, scanned bytes or capacity, and configuration |
| Clean build and deployment | Tool versions, commands executed, manual steps, and end-to-end output |

Results will link to the corresponding records in [evidence/](evidence/README.md), including unsuccessful runs and known limitations. Virtual-source tests will be reported separately from physical-device tests.
