# T4.6 · Load summary (10 vs 100 simulated sources)

- **task:** [T4.6](../../docs/tasks.md). Owner Bui Quang Nam Anh, reviewer Tran Le Tuan Anh.
- **input:** the six accepted runs in `evidence/T4.4/` (3 × 10 sources, 3 × 100 sources). The failed run `dev-cohort10-run03` is skipped by the script because its status is not `completed`; it is described in `evidence/T4.4/run.md`.
- **code:** `scripts/load_summary.py` (reads only the run folders, no AWS calls).
- **status:** DONE, waiting for review.

## 1. How to reproduce

```powershell
python scripts/load_summary.py evidence/T4.4 evidence/T4.6
```

Output: `summary.md` (table) and `load.png` (chart) in this folder.

What each column means:
- **F/G:** samples found in both DynamoDB and S3 with a matching hash / samples generated, from `reconcile.txt`.
- **Ramp, Peak conn, Conn-min, CPU:** from `manifest.json`, as recorded by the runner.
- **PUBACK latency:** for each sample, the time from `publish_attempt` to `puback` in `events.jsonl`. Both timestamps come from the generator's own clock, so the generator clock does not need to be synced. It measures the round trip from the laptop to AWS IoT Core and back. It does not include the SQS → Lambda → DynamoDB/S3 part.

## 2. Results

| Run | Sources | F/G | Ramp (s) | Peak conn | Conn-min | CPU (s) | PUBACK p50 / p95 / max (ms) |
|---|---|---|---|---|---|---|---|
| dev-cohort10-run01 | 10 | 50/50 | 1.7 | 10 | 39.0 | 1.23 | 199 / 257 / 353 |
| dev-cohort10-run02 | 10 | 50/50 | 2.1 | 10 | 39.1 | 0.89 | 201 / 212 / 214 |
| dev-cohort10-run04 | 10 | 50/50 | 1.9 | 10 | 39.0 | 0.80 | 203 / 225 / 238 |
| dev-cohort100-run01 | 100 | 500/500 | 10.7 | 100 | 345.4 | 8.81 | 195 / 233 / 287 |
| dev-cohort100-run02 | 100 | 500/500 | 10.7 | 100 | 345.4 | 8.58 | 201 / 240 / 327 |
| dev-cohort100-run03 | 100 | 500/500 | 10.7 | 100 | 345.2 | 8.47 | 203 / 227 / 269 |
| **mean, 10 sources** | 10 | | 1.9 | | 39.0 | 0.97 | 201 / 231 / 268 |
| **mean, 100 sources** | 100 | | 10.7 | | 345.3 | 8.62 | 200 / 233 / 294 |

![Load summary](load.png)

## 3. What the numbers show

- **No loss at either level:** 150/150 and 1500/1500 samples stored with a matching hash.
- **PUBACK latency does not change with load:** p50 is about 200 ms at both 10 and 100 sources, and p95 is about 230 ms. Ten times more sources did not slow down IoT Core's acknowledgement. Most of the 200 ms is likely the network round trip from the laptop (Vietnam) to ap-southeast-2 (Sydney). This is an inference; the network path was not measured.
- **Generator cost grows about linearly:** CPU goes from about 1 s to about 8.6 s per run (×9), and connection-minutes from 39 to 345 (×8.9) for ×10 sources. 8.6 s of CPU in a run of about 5.5 minutes is under 3 % of one core.
- **Ramp time follows the generator's own rate limit:** 100 connections at 10 connects/s take about 10.7 s. The cloud did not slow the ramp down.

## 4. Limits

**Generator side**
- One laptop, one Python process, one network. The failed run `dev-cohort10-run03` shows that a short outage of the laptop's network breaks a run even when the cloud is healthy.
- The runner config caps the load: at most 100 clients, 10 connects/s, 10 publishes/s. So 100 sources is the largest load this setup can produce without changing the config.
- RAM was not measured (see `evidence/T4.4/run.md`).
- Each source sends one sample per minute. At 100 sources this is about 1.7 messages/s.

**Cloud side**
- The highest load tested (about 1.7 messages/s, 100 concurrent connections) is far below the account quotas checked in T4.4: IoT Core connect 3000/s, inbound publish 20000/s, 500000 concurrent connections. The tightest known limit is the account's Lambda concurrency of 10.
- No cloud metric got worse between 10 and 100 sources. The test therefore shows that the pipeline handles this load. **It does not find the pipeline's maximum.**
- The PUBACK latency covers only the path up to IoT Core. Delay inside the cloud (SQS → Lambda → DynamoDB/S3) is not part of this summary. It is measured separately in T6.4.
