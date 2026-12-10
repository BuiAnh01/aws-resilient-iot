# Evidence · Verification records

## Purpose

Let another person trace what was tested, under which conditions, and why a conclusion is justified. Keep **passed, failed and insufficient-data** results, not just screenshots of successful runs.

## Index

| Task | Owner | Evidence | Result |
| --- | --- | --- | --- |
| T0.2 AWS account | B | | |
| T1.2 WiFi/NTP/MQTT-TLS | B | | |
| T2.1 Consumer artifact | B | | |
| T2.2 Contracts | B | | |
| T3.4 Parquet generation | C | [T3.4/run.md](T3.4/run.md) | 1892 raw objects = 1892 Parquet rows; key+hash check returns 0 rows |
| T3.5 Three-store comparison | C | [T3.5/run.md](T3.5/run.md) | DynamoDB, raw and Parquet agree; late data goes to a new Parquet generation |
| T3.6 Query cost and speed | C | [T3.6/run.md](T3.6/run.md) | DynamoDB fastest for point queries; Parquet scans about 80x fewer bytes than raw |
| T4.4 Load runs | A | | |
| T4.6 Load summary | C | [T4.6/run.md](T4.6/run.md) | PUBACK p95 231 ms (10 devices) and 233 ms (100 devices); all samples reconciled |
| T5.1 Terraform dev | C | [T5.1/terraform-state.md](T5.1/terraform-state.md) | Dev stack deployed with Terraform; smoke test passed |
| T5.3 Alarms | C | [T5.3/run.md](T5.3/run.md) | 4 alarms, each triggered by a real fault and back to OK |
| T5.4 Clean clone, CI, rebuild | C | [T5.4/run.md](T5.4/run.md) | CI green; full rebuild in about 4 min; inventory-layer bug found and fixed |
| T5.5 Usage and billing | C | [T5.5/run.md](T5.5/run.md) | 0.0212 USD for 2026-12-09 before credit; about 1.09 USD/month for one ESP32 |
| T6.4 Latency and freshness | C | [T6.4/run.md](T6.4/run.md) | NFR-01 p95 1.80 s, NFR-02 p95 8.0 s: PASS |

## Before starting

Choose the check and expected outcome before execution. Distinguish illustrations, synthetic fixtures, local tests, live AWS and physical hardware. Completing a lesson does not verify a project requirement.

## Suggested organization after the first run

Create a folder such as `<date>-<experiment>/` only when it has real content. It may contain:

- A note identifying requirement, author/reviewer, commit/versions, configuration, UTC window and fault/recovery steps.
- Original source ledgers, logs, manifests, measurements and relevant photographs of the real circuit.
- Expected versus observed behavior, calculation method, conclusion and limits.

Names such as `run.md`, `manifest.json` and `measurements.csv` are suggestions. Do not create empty output folders or placeholder results in advance.

## Outputs and verification

A reviewer can trace the conclusion to original data and recompute it. Dual-store agreement requires key/hash comparison over the same drained run, not matching count screenshots. A circuit photograph shows a setup; it does not prove sensor accuracy. State incomplete-ledger or invalid-clock limits explicitly.

Review secrets/private account information before committing and describe redactions. Large/private artifacts may stay in shared internal storage with stable links and appropriate integrity identifiers. Never use AI-generated measurements as evidence. For a CV, publish appropriate results and explain known limits.
