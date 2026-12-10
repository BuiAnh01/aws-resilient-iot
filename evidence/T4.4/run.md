# T4.4 · Six load runs (10 and 100 simulated sources)

- **task:** [T4.4](../../docs/tasks.md). Owner Tran Le Tuan Anh. The runs were executed by Bui Quang Nam Anh on his machine, which holds the simulator certificates.
- **date (UTC):** 2026-12-09, 09:34–10:49
- **environment:** live AWS dev, region ap-southeast-2, account `<account-id>` (redacted). Pipeline as in `evidence/T5.1/terraform-state.md`, with the device inventory shipped to the Lambda as a layer (`infra/pipeline.tf`).
- **code:** simulator from commit `a289e68` (unchanged); `scripts/reconcile.py` and `scripts/provision_sim.py` added with this evidence.
- **status:** PASSED for 3 runs at each level. One extra 10-source run failed, and its result is kept below.

## 1. What was checked

The task asks for 10 and 100 sources × 5 one-minute slots × 3 runs, with a drain between runs, a separate generated ledger (G) and stored set (F) per run, and separate measurements of CPU, RAM, connection minutes and peak concurrency.

- **G (generated):** `generated.jsonl` written by the runner. One line per sample with `env`, `device_id`, `seq`, `sample_hash`.
- **F (found):** for every G line, `scripts/reconcile.py` reads DynamoDB `cc-dev-telemetry` by key (`<env>#<device_id>`, `seq`). A sample counts only if **all** of these hold:
  - the item exists
  - `complete = true`
  - `sample_hash` equals the ledger hash
  - the S3 object at the item's `raw_key` exists

  The output is kept as `reconcile.txt` in each run folder.
- **Drain:** each reconcile ran 45 s after the runner finished and before the next run started. Every accepted run reached 100 %, so the pipeline was drained between runs.

## 2. Setup

| Item | Value |
|---|---|
| Generator machine | Windows 11 laptop, AMD Ryzen 7 8840HS, 15.3 GB RAM, Python 3.14.6, paho-mqtt 2.1.0, one process |
| Identities | `sim-load-001` … `sim-load-100`, one AWS IoT certificate and Thing each; per-device policy allows only its own client ID and topic. `cohort-10` = first 10 of `cohort-100`. |
| Limits (`config.dev.json`) | connect 10/s, publish 10/s, parallel 20, max clients 100, ramp ≤ 300 s, CONNACK/PUBACK timeout 3 s |
| Verified headroom | IoT Core connect 3000/s, inbound publish 20000/s, 500000 concurrent connections (Service Quotas); Lambda account concurrency 10 |
| Clock | `--synced-clock` not used: samples are `UNSYNCED` with `sample_ts = null` |
| Checkpoint | one shared SQLite checkpoint, initialised once (`first_seq = 0`) before run 1; later runs continue the sequence |
| Seed | 3141 for every run |

Command per run (cohort and output folder change):

```powershell
python -m simulator.runner run --live --inventory .local/simulator/handoff-dev/cohort-10.json `
  --approved-inventory infra/inventory.json --config .local/simulator/config.dev.json `
  --private-dir .local/simulator/private-dev --checkpoint .local/simulator/dev-seq.sqlite3 `
  --seed 3141 --output .local/simulator/dev-cohort10-run01
python scripts/reconcile.py .local/simulator/dev-cohort10-run01
```

## 3. Results

| Run | Window start (UTC) | Runner status | Connected / peak | G | F (both stores, hash match) | Connection-minutes | Process CPU (s) | Ramp (s) | Counted |
|---|---|---|---|---|---|---|---|---|---|
| dev-cohort10-run01 | 09:34:26 | completed | 10 / 10 | 50 | 50 | 39.03 | 1.23 | 1.7 | yes |
| dev-cohort10-run02 | 10:14:33 | completed | 10 / 10 | 50 | 50 | 39.06 | 0.89 | 2.1 | yes |
| dev-cohort10-run03 | 10:28:19 | **slots_incomplete** | 10 / 10 | 50 | **38** | 29.78 | 0.83 | 1.9 | no (kept as a failed run) |
| dev-cohort10-run04 | 10:44:11 | completed | 10 / 10 | 50 | 50 | 39.03 | 0.80 | 1.9 | yes (replaces run03) |
| dev-cohort100-run01 | 09:40:21 | completed | 100 / 100 | 500 | 500 | 345.40 | 8.81 | 10.7 | yes |
| dev-cohort100-run02 | 10:20:43 | completed | 100 / 100 | 500 | 500 | 345.36 | 8.58 | 10.7 | yes |
| dev-cohort100-run03 | 10:36:01 | completed | 100 / 100 | 500 | 500 | 345.19 | 8.47 | 10.7 | yes |

Accepted runs: 3 × 10 sources (150/150 samples) and 3 × 100 sources (1500/1500 samples). No accepted sample was missing, incomplete or stored with a different hash. Raw data: the run folders next to this file (`manifest.json`, `events.jsonl`, `generated.jsonl`, `inventory.json`, `reconcile.txt`).

## 4. Failed run: dev-cohort10-run03

From `events.jsonl`:

| Slot | Result |
|---|---|
| 1–3 | 10/10 PUBACK |
| 4 (10:31:20Z) | 3 PUBACK, 7 `puback_timeout` |
| between 4 and 5 | all 10 reconnects failed (6 TCP `TimeoutError`, 4 `connack_timeout`) |
| 5 | 10 `not_connected`: generated but not sent |

The runner reported this correctly: it kept all 50 samples in G, marked the slots as missed, and exited with status `slots_incomplete` instead of re-sending later to hide the gap.

Reconcile (38/50):
- **Slot 5:** the 10 samples are missing because they were never sent.
- **Slot 4:** of the 7 PUBACK timeouts, **5 samples were stored anyway** (complete, hash match). The broker received them, but the acknowledgement did not reach the generator. 2 samples (`sim-load-003` and `sim-load-004`, seq 23) never reached the pipeline. They are not in DynamoDB and not in the DLQ.

Likely cause: a network outage of about one minute **on the generator side**. During the same minutes the real ESP32 kept delivering through the same IoT endpoint: seq 466 was received at 10:30:57Z, seq 467 at 10:31:59Z, seq 468 at 10:32:56Z. This is an inference; the laptop's network was not logged.

## 5. Limits

- **RAM was not measured.** The runner records process CPU, connection-minutes and peak connections but not memory, so the RAM figure is missing. Add a peak-RSS measurement (or watch Task Manager) in a later run if needed.
- One generator machine and one network; results show the pipeline handles this load, not its maximum.
- Samples are `UNSYNCED` (generator clock not verified), so no end-to-end latency is derived from `sample_ts`.
- The DLQ was not empty after the runs: it held 5 distinct messages, all from `sim-001` (boot IDs `boot-conflict`, `boot-t25-rule`, `boot-t25-pause`, `boot-t26`), published 09:54–10:01Z by a separate test. None came from a `sim-load` device, and every accepted load sample was reconciled.
- CloudWatch screenshots (SQS sent/visible messages, Lambda invocations/errors) are illustrations only and are not required for the conclusion above.
