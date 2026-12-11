# T5.4 · Clean clone, CI and rebuild

- **task:** [T5.4](../../docs/tasks.md). Owner Bui Quang Nam Anh.

Status: DONE. Date: 2026-12-10 (times in UTC).

## 1. CI

A pull request to `main` ran the workflow on commit `2da274a`: run `48512193096`, conclusion **success**, 09:12:41–09:16:03Z.

| Job | Checks |
| --- | --- |
| `firmware-build` | PlatformIO 6.2.0, `pio run -d firmware -e p0` (P0 build) |
| `cloud-tests` | `pip install -r requirements-dev.txt`, `unittest tests/test_validation.py` |
| `terraform-check` | `terraform fmt -check -recursive`, `init -backend=false`, `validate` (Terraform 1.17.3) |

This was the first CI run of the repository. `ci.yml` runs only on a push or pull request to `main`, and until that pull request `main` did not contain `ci.yml`.

## 2. Clean clone and rebuild

A fresh `git clone` in an empty folder, then a full stack in a separate Terraform workspace `rebuild` (resources `cc-rebuild-*`). The `dev` workspace was not touched except for the fix in section 3.

| Step | Start | Time |
| --- | --- | --- |
| `git clone` | 09:03:58 | 3 s |
| Python 3.11.18 venv + `pip install -r requirements-dev.txt` | | 29 s |
| `unittest tests/test_validation.py` (11 tests OK) | | < 1 s |
| `terraform fmt -check`, `init -backend=false`, `validate` (first provider download) | | 60 s |
| Manual: create certificate `rb-sim-001`, add it to `inventory.json` (env `rebuild`), copy cert files to `.local/certs/` | 09:14:51 | 2 s + copy |
| Manual: build `dist/consumer.zip` with `scripts/package_lambda.py` (Python 3.11) | | 17 s |
| `terraform init`, `workspace new rebuild` | | 3 s |
| `terraform plan` (25 to add) | | 4 s |
| `terraform apply` (25 added) | 09:15:47 | 83 s |
| `smoke_publish.py` as `rb-sim-001` → PUBACK | 09:17:17 | 5 s |
| **Failed:** consumer init error, see section 3 | 09:17:27 | |
| Fix + `terraform apply` (layer replaced, Lambda updated) | 09:19:51 | 23 s |
| Same message retried by SQS, stored (`created_epoch` 09:20:29) | | |

Commands and machine work add up to about 4 min. The manual steps are writing the commands, the certificate and the zip.

Result of the slice after the fix:
- Log: `{"env":"rebuild","run_id":"rebuild-01","device_id":"rb-sim-001","seq":["1796894238"],...,"status":"COMPLETE","error":null}`.
- DynamoDB `cc-rebuild-telemetry`: `pk = rebuild#rb-sim-001`, `seq = 1796894238`, `complete = true`.
- S3: `raw/env=rebuild/source=simulated/run_id=rebuild-01/device_id=rb-sim-001/seq=1796894238.json` (400 B).
- DLQ: 0 messages.

The first delivery failed at Lambda init and was retried by SQS after the 60 s visibility timeout, so the sample was not lost.

## 3. Problems found

1. **The inventory layer broke every environment except `dev`.** `cloud/validation.py` (`load_inventory_devices`) rejects the whole list if any entry has an `env` different from the Lambda's `APP_ENV`. Terraform shipped the whole `inventory.json`, which holds 102 dev devices, so the `rebuild` Lambda failed with `InvalidMessage("Invalid Environment")`. The same would happen in `prod`, and in `dev` as soon as a non-dev device is added to `inventory.json`.
   - Fix in `infra/pipeline.tf`: the layer contains only `[for d in local.inventory.devices : d if d.env == local.env]`.
   - Applied to `rebuild` (09:19:51) and to `dev` (09:21:29: 1 added, 1 changed, 1 destroyed). The dev layer holds 102 devices, all `env = dev`.
   - Dev check after the change: `smoke_publish.py` as `sim-001`, seq `1796894695`, `COMPLETE` at 09:25Z.
2. **`dist/consumer.zip` is not in Git** (`.gitignore`: `dist/`). A clean clone must build it. Built with Python 3.11, the zip contains `typing_extensions` 4.16.0, so the init crash from T5.1 (zip built with Python 3.14) does not happen. SHA-256 of this build: `3D8CB309AC4DFDD4B1A13E109A309123B6B4A90E62D0BE4329789AC73F6AAABC`.
3. **The `env_check` precondition allowed only `dev` and `prod`.** It was changed to `local.env != "default"` so that a throwaway workspace can be built.
4. **CI had never run** (section 1).

## 4. Cleanup

| Time | Action |
| --- | --- |
| 09:25:30 | `aws s3 rm --recursive` on `cc-rebuild-raw-265544358082` (1 object). Outside `dev`, `force_destroy` is off, so the bucket must be emptied first. |
| 09:25:30–09:27:19 | `terraform destroy` in workspace `rebuild`: 25 destroyed (109 s) |
| after | Certificate `18b23d4a…dac6d` set INACTIVE and deleted; `.local/certs/rb-sim-001/` removed; `rb-sim-001` removed from `inventory.json` |
| after | Check: no resource tagged `Env = rebuild`, no log group containing `rebuild`, no layer `cc-rebuild-inventory`, no Thing `rb-sim-001` |

## 5. Limits

- The slice used a simulated device on the real AWS pipeline. The ESP32 was not moved to `rebuild`: that needs a firmware build with another topic, which is Tran Le Tuan Anh's part.
- The ESP32 had stopped sending at about 08:17Z (last seq 627), before this test, so it could not be used to check dev after the layer change. The `cc-dev-esp32-no-fresh-sample` alarm was in ALARM, as expected.
- One run only, from one laptop. The times include the network from Vietnam to Sydney.
