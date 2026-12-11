# Scripts

Run from the repository root after `pip install -r requirements-dev.txt`. The scripts that call AWS use your current credentials and region `ap-southeast-2`.

| Script | What it does | Used in |
| --- | --- | --- |
| `package_lambda.py` | Builds `dist/consumer.zip` for the Lambda and prints its SHA-256 | `infra/README.md` |
| `smoke_publish.py <endpoint> [seq] [temperature]` | Sends one sample as `sim-001` and waits for the PUBACK | `infra/README.md` |
| `provision_sim.py <cohort.json>` | Creates a certificate for each virtual device and adds it to `infra/inventory.json` | `simulator/README.md` |
| `reconcile.py <run-dir>` | Checks every sample in a run's `generated.jsonl` against DynamoDB and S3 by key and hash | [T4.4](../evidence/T4.4/run.md) |
| `load_summary.py evidence/T4.4 evidence/T4.6` | Builds the table and chart of the load runs, without calling AWS | [T4.6](../evidence/T4.6/run.md) |

Task IDs such as T4.4 are listed in [`docs/tasks.md`](../docs/tasks.md).
