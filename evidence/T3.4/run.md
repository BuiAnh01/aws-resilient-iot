# T3.4 · Raw → Parquet (generation 001)

- **task:** [T3.4](../../docs/tasks.md). Owner Bui Quang Nam Anh, reviewer Tran Le Tuan Anh.
- **date (UTC):** 2026-12-10, 03:2x
- **environment:** live AWS dev, region ap-southeast-2, Athena workgroup `primary` (engine default), query results in `s3://cc-dev-raw-<account-id>/athena-results/`.
- **code:** `analytics/create_parquet.sql`. Each statement was run by hand with `aws athena start-query-execution`, one at a time. No crawler, no Glue ETL job, no schedule.
- **status:** DONE, waiting for review.

## 1. Closed dataset

UTC day **2026-12-09**, all sources. This day is over, and all raw objects in the bucket have `received_ts` on that day:

| Raw prefix | Objects |
|---|---|
| `raw/env=dev/source=real/run_id=esp32-dev-01/` | 200 |
| `raw/env=dev/source=simulated/run_id=load/` (T4.4 runs, incl. failed run03) | 1688 |
| `raw/env=dev/source=simulated/run_id=sim-dev-01/` | 4 |
| **Total** | **1892** |

The day is taken from `received_ts` (AWS IoT receive time). `sample_ts` is not used because simulated samples and some ESP32 samples are `UNSYNCED` (`sample_ts = null`).

Reconciliation status of the input: the simulated load runs were reconciled against their generated ledgers in `evidence/T4.4/` (G = F for every accepted run). The ESP32 samples of that day have no independent ledger. Their comparison across DynamoDB, raw and Parquet is done in T3.5.

## 2. Steps and results

| # | Statement | Query ID | Engine time (ms) | Scanned (bytes) | Result |
|---|---|---|---|---|---|
| 1 | `CREATE DATABASE IF NOT EXISTS cc_dev` | 14486981-b822-48c7-bd8b-ea520689fd50 | 299 | 0 | ok |
| 2 | `CREATE EXTERNAL TABLE cc_dev.raw` (JSON SerDe, location `raw/`, no partitions) | 49aabf8d-8f98-4df9-a59d-3b18032e7071 | 280 | 0 | ok |
| – | `SELECT count(*), count(DISTINCT "$path") FROM cc_dev.raw` | 60bd8d4a-9cf7-49dc-8757-19fed270691e | 1162 | 705,208 | 1892 rows from 1892 files (subfolders are read) |
| 3 | CTAS `cc_dev.telemetry_g001` → `parquet/gen=001/`, partitioned by `day`, `source` | adbb3697-931f-4dca-94d6-0bd58004141a | 1632 | 705,208 | ok |
| 4 | Key + hash check raw ↔ Parquet (full outer join on `device_id`, `seq`, `sample_hash`) | ae858c16-50ec-4dda-8dd5-b782d25664c6 | 1129 | 784,823 | **0 rows** (nothing missing on either side) |
| – | `SELECT day, source, count(*) FROM cc_dev.telemetry_g001 GROUP BY 1,2` | 99816e07-a2f5-4778-943d-e88b039cef54 | 538 | 0* | real 200, simulated 1692 (sum 1892) |

\* Athena reports 0 bytes for this query because it is answered from Parquet metadata.

`seq` is stored as `bigint` in Parquet (raw JSON holds it as a string), the same type as the DynamoDB sort key.

## 3. Output generation 001

| Partition | Files | Bytes |
|---|---|---|
| `day=2026-12-09/source=real/` | 4 | 18,817 |
| `day=2026-12-09/source=simulated/` | 4 | 101,026 |
| **Total** | **8** | **119,843** |

Raw input: 1892 objects, 705,208 bytes. Parquet output: 8 objects, 119,843 bytes.

Published for queries: table `cc_dev.telemetry_g001` (checked in step 4).

## 4. Rules for reruns and late data

- A rerun or late data creates a new table and prefix (`telemetry_g002`, `parquet/gen=002/`). Generation 001 is not changed or appended to. Athena CTAS fails if the target prefix is not empty.
- Rebuild after `terraform destroy`/`apply`: run steps 1–2 of `analytics/create_parquet.sql` again. The Glue catalog is not managed by Terraform.

## 5. Limits

- The raw table has no partitions, so every query on it scans all raw objects (705 KB now). This is fine at this size. Queries for analysis should use the Parquet table.
- Partition `source=simulated` mixes the T4.4 load runs and four `sim-dev-01` test samples. Use `run_id` to separate them.
