# T3.5 · DynamoDB / raw / Parquet comparison and late data

- **task:** [T3.5](../../docs/tasks.md). Owner Bui Quang Nam Anh, reviewer Tran Le Tuan Anh.
- **date (UTC):** 2026-12-10, 03:4x–04:00
- **environment:** live AWS dev, ap-southeast-2. Athena workgroup `primary`, Glue database `cc_dev` (see `evidence/T3.4/run.md`).
- **code:** `analytics/compare.py`, `analytics/create_parquet.sql`, `scripts/smoke_publish.py` (unchanged).
- **status:** DONE, waiting for review.

## 1. What the script checks

`python analytics/compare.py <day> <parquet_table>`

- **Part 1, key + hash:** builds the set of `(device_id, seq, sample_hash)` for one UTC day from each store, then prints every key that one store has and another does not. It also counts DynamoDB items with `complete = false`.
  - DynamoDB: full Scan. The day is read from `received_ts` inside `raw_json`, because the item has no day attribute.
  - raw: Athena on `cc_dev.raw`, day = `substr(received_ts, 1, 10)`.
  - Parquet: Athena on the given generation table, partition `day`.
- **Part 2, three questions** (from T3.1), asked on all three paths. The raw and Parquet paths use the same SQL text and differ only in the source table:

| Question | DynamoDB | raw / Parquet (Athena) |
|---|---|---|
| Q1 latest sample of `esp32-01` | Query `pk = dev#esp32-01`, descending | `ORDER BY seq DESC LIMIT 1` |
| Q2 `esp32-01`, seq 400–450 | Query on the same key, rows in range | `WHERE seq BETWEEN 400 AND 450 ORDER BY seq` |
| Q3 run `load`: count, min/max/avg temperature | **Scan** (baseline only; DynamoDB has no key for a run) | `count/min/max/round(avg, 3) WHERE run_id = 'load'` |

Results compare `(seq, sample_hash)` pairs for Q1/Q2 and the four numbers for Q3. `MATCH` means all three paths returned the same value.

## 2. Closed day 2026-12-09, generation g001

Output: `compare-2026-12-09-g001.txt`

| Check | DynamoDB | raw | Parquet g001 |
|---|---|---|---|
| Key + hash set | 1892 | 1892 | 1892 |
| Keys missing in any store | – | – | – (none) |
| `complete = false` | 0 | | |
| Q1 latest `esp32-01` | seq 559, hash `3813…80eb` | same | same → **MATCH** |
| Q2 seq 400–450 | 48 rows | 48 rows | 48 rows → **MATCH** (same seq + hash) |
| Q3 run `load` | 1688, 22.016, 31.999, 26.997 | same | same → **MATCH** |

## 3. Late data

The closed unit for this test is a small run on 2026-12-10 (all `sim-001` samples received that day). The test shows:
- samples that arrive after CTAS are detected;
- they are added through a new generation;
- the old generation is not changed.

| Time (UTC) | Step | Result |
|---|---|---|
| 03:53:52–03:54:05 | 3 samples published (`smoke_publish.py`), consumer running | stored, `complete = true` |
| 03:54:35 | SQS → Lambda event source mapping disabled (`aws lambda update-event-source-mapping --no-enabled`) | state `Disabled` |
| 03:54:45–03:54:53 | 2 samples published | **still processed** (stored 03:54:45, 03:54:53). Lambda's pollers stopped some seconds after the state showed `Disabled`. They count as normal samples of the run. |
| 03:56:47–03:56:53 | 2 more samples published (seq 1796875001, 1796875008) | held in SQS: `ApproximateNumberOfMessages = 2`, not in DynamoDB |
| 03:58:12 | Run closed; CTAS **g002** for day 2026-12-10 | compare: DynamoDB 5, raw 5, Parquet 5, no difference (`late-1-before-g002.txt`) |
| 03:58:45 | Mapping enabled again | both held samples stored at 03:58:52 |
| 03:59:05 | compare against g002 | DynamoDB 7, raw 7, Parquet **5**: `MISSING in Parquet` for exactly the 2 late keys (`late-2-after-g002.txt`) |
| 03:59:50 | CTAS **g003** for day 2026-12-10 | compare: DynamoDB 7, raw 7, Parquet 7, no difference (`late-3-g003.txt`) |

The late samples keep their original receive time: `received_ts` = 03:56:47 and 03:56:53, although they were stored at 03:58:52. So they belong to the run that was already closed, not to a later one.

g002 was not changed: its 2 files still have the 03:58 timestamp after g003 was built. Queries move to the new generation by using table `telemetry_g003`.

Part 2 is skipped for day 2026-12-10, because that day has no `esp32-01` or `load` data.

### CTAS cost per generation

| Generation | Day | Rows | Query ID | Engine / total time (ms) | Raw scanned (bytes) | Parquet objects | Parquet bytes |
|---|---|---|---|---|---|---|---|
| g001 | 2026-12-09 | 1892 | adbb3697-931f-4dca-94d6-0bd58004141a | 1632 / 1783 | 705,208 | 8 | 119,843 |
| g002 | 2026-12-10 | 5 | bf6340d1-8d4a-4370-9089-4f7faa00a6bd | 1351 / 1524 | 707,173 | 2 | 3,758 |
| g003 | 2026-12-10 | 7 | 22ffb346-70bd-4347-b7e1-2f2278e42116 | 1367 / 1494 | 707,959 | 4 | 7,263 |

Each CTAS scans the whole raw table (about 707 KB), even for a 5-row day, because the raw table has no partitions. At this size, CTAS time is about 1.5 s whatever the row count.

## 4. Limits

- Part 2 was run on one closed day (2026-12-09) only.
- The key/hash comparison is complete only for samples that reached the pipeline. A sample that never left the device (or the generator) is found only against an independent ledger G, as in T4.4.
- Disabling the event source mapping does not stop processing immediately. In this test, two samples published about 10 s after the state showed `Disabled` were still processed.
