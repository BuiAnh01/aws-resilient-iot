# Evidence T3.6@base: Query timing on the three paths

- **producer_task:** T3.6@base (owner Member C, reviewer Member A).
- **date (UTC):** 2026-12-10, 04:29:13–04:30:22
- **environment:** live AWS dev, ap-southeast-2. Client: the same Windows laptop as in T4.4 (Vietnam → Sydney), Python 3.14, boto3.
- **code:** `analytics/bench.py` (same three questions as `analytics/compare.py`).
- **dataset:** closed day 2026-12-09, Parquet generation `telemetry_g001`. Its contents across the three stores were checked in T3.5 (1892 keys + hashes in each).
- **status:** DONE, waiting for review.

## 1. Method

```powershell
python analytics/bench.py 2026-12-09 telemetry_g001 evidence/T3.6
```

- 5 rounds. Each round runs Q1, Q2, Q3 on DynamoDB, Athena raw and Athena Parquet, in that order, so that no path always runs last. Total 45 runs.
- Athena: workgroup `primary`, **result reuse disabled** on every query (`ResultReuseByAgeConfiguration.Enabled = false`).
- DynamoDB:
  - Q1: Query `pk = dev#esp32-01`, descending, `Limit = 1`.
  - Q2: Query with `seq BETWEEN 400 AND 450`.
  - Q3: Scan of the whole table, filtered on the client. This is a baseline only, because DynamoDB has no key for a run.
- Measured per run:
  - **wall ms:** client wall-clock time from the request to the full result, including the network round trip.
  - **Athena engine ms** and **scanned bytes**.
  - **DynamoDB consumed RCU**, summed over all pages.
  - **result_ok:** the answer equals the first answer to that question.
- Raw data: `runs.csv` (45 rows). Table: `summary.md`.

## 2. Results (n = 5 per question and path: median, min–max)

| Question | Path | Wall ms median (min–max) | Athena engine ms median | Scanned bytes | DynamoDB RCU | Results OK |
|---|---|---|---|---|---|---|
| Q1 latest `esp32-01` | DynamoDB | 209 (170–2100) | – | – | 0.5 | 5/5 |
| | Athena raw | 1910 (1581–3030) | 954 | 707,959 | – | 5/5 |
| | Athena Parquet | 1508 (1086–1741) | 476 | 8,843 | – | 5/5 |
| Q2 `esp32-01` seq 400–450 | DynamoDB | 355 (352–415) | – | – | 4.0 | 5/5 |
| | Athena raw | 1889 (1527–1939) | 903 | 707,959 | – | 5/5 |
| | Athena Parquet | 1540 (1347–1658) | 532 | 8,843 | – | 5/5 |
| Q3 run `load` aggregate | DynamoDB (Scan) | 2226 (2127–3858) | – | – | 149.5 | 5/5 |
| | Athena raw | 1888 (1862–1939) | 941 | 707,959 | – | 5/5 |
| | Athena Parquet | 1567 (1096–1665) | 514 | 8,466 | – | 5/5 |

All 45 answers matched; no run was dropped.

## 3. What the numbers show

- **Lookups by key (Q1, Q2): DynamoDB is the fastest path.** It answers in about 0.2–0.4 s and reads only the items it needs: 0.5 RCU for one item, 4 RCU for 48 items. Athena needs about 1.5–1.9 s for the same answer, mostly fixed query overhead.
- **Aggregate over a run (Q3): DynamoDB has to Scan the whole table.** That costs 149.5 RCU, and the cost grows with the table, not with the question. Athena Parquet answered faster (1.6 s vs 2.2 s) and read only the needed columns of one partition.
- **Parquet vs raw on the same Athena question:**
  - Parquet scanned about 80 times fewer bytes (8.5–8.8 KB vs 708 KB).
  - Its engine time was about half (≈ 0.5 s vs ≈ 0.9 s).
  - Raw has no partitions and is read in full every time, so it also reads samples of other days (the 2026-12-10 test samples), which are filtered out afterwards.
- This supports the split in ADR-02: DynamoDB for "show device X now", Parquet + Athena for history and aggregates, raw as the source for rebuilding Parquet.

## 4. Limits

- **n = 5 per cell:** only median and min/max are reported. No p95 or general claim is made.
- **Small dataset (1892 samples, 708 KB raw).**
  - Athena time is dominated by fixed overhead, so the speed gap will look different on a larger dataset.
  - Athena bills at least 10 MB per query, so at this size the 80× byte difference does not yet change the Athena price.
  - The prices themselves are handled in T5.5.
- **Wall time includes the laptop-to-Sydney network.** It compares the paths with each other from one client; it is not server-side latency. The Q1 DynamoDB maximum (2100 ms) is the first call of the script, which includes opening the connection.
- **Q1 on DynamoDB reads the global latest item** (`Limit = 1`), not "latest within the day". It equals the closed-set answer only because `esp32-01` has sent nothing after 2026-12-09. If the ESP32 sends again, Q1 on DynamoDB will return a newer seq than the Parquet table.
