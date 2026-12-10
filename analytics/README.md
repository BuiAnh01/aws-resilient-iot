# Analytics

Turns the raw JSON in S3 into Parquet with Athena, then checks that DynamoDB, raw JSON and Parquet hold the same samples, and times the same three questions on each.

| File | Role |
| --- | --- |
| `create_parquet.sql` | Athena statements, run by hand: raw table, then one Parquet table per closed UTC day, then a key + hash check |
| `compare.py` | Compares the three stores by `(device_id, seq, sample_hash)` and runs the three questions on each |
| `bench.py` | Runs each question 5 times per store and writes `runs.csv` |

The three questions:

1. latest sample of `esp32-01`;
2. `esp32-01` samples with seq 400 to 450;
3. count, min, max and mean temperature of the load-test run `load`.

## Run

Use credentials for the dev account. The scripts use region `ap-southeast-2`, table `cc-dev-telemetry` and the Athena database `cc_dev`; Athena results go to `athena-results/` in the raw bucket.

1. Wait until the UTC day is over and the SQS queue is empty, so no more samples arrive for that day.
2. Run the statements in `create_parquet.sql` in the Athena console. The last one must return 0 rows.
3. Compare and benchmark:

   ```bash
   python analytics/compare.py 2026-12-09 telemetry_g001
   python analytics/bench.py 2026-12-09 telemetry_g001 evidence/T3.6
   ```

Each conversion writes a new table and S3 prefix (`telemetry_g002`, `parquet/gen=002/`) and never overwrites an old one. Samples that arrive late for a day go into the next generation.

The bucket name and account ID are written in the scripts and the SQL. Change them for another account.

Results: [T3.4](../evidence/T3.4/run.md) (conversion), [T3.5](../evidence/T3.5/run.md) (comparison and late data), [T3.6](../evidence/T3.6/run.md) (timing). Task IDs are listed in [`docs/tasks.md`](../docs/tasks.md).
