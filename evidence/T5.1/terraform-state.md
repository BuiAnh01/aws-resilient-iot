# T5.1 · Terraform and state

- **task:** [T5.1](../../docs/tasks.md). Owner Bui Quang Nam Anh, reviewer Tran Le Tuan Anh.
- **code:** `infra/`
- **terraform:** 1.17.x, providers pinned in `infra/.terraform.lock.hcl` (aws 6.75.0, external 2.4.2)
- **environment applied:** `dev` only, region ap-southeast-2, account `<account-id>` (redacted)
- **date (UTC):** 2026-12-09
- **status:** PARTIAL (encrypted state backup still to be made; prod not applied)

Account ID and the IoT endpoint prefix are redacted below as `<account-id>` and `<endpoint-prefix>`.

## 1. What was checked

| Requirement | How it is met | Result |
|---|---|---|
| Dev/prod separated by **name** | Every resource name starts with `cc-${terraform.workspace}` (`cc-dev-telemetry`, `cc-dev-raw-<account-id>`, IoT rule `cc_dev_telemetry`, …). | Met for dev. Prod would get `cc-prod-*`; not applied. |
| Dev/prod separated by **state** | One Terraform workspace per env: state in `infra/terraform.tfstate.d/<env>/`. The `default` workspace is rejected by a precondition in `main.tf`. | Met for dev. |
| Dev/prod separated by **permissions** | Each IAM role/policy is per env and scoped to that env's ARNs only (queue, table, `raw/*` prefix of the env's bucket, log groups). Each device policy allows only `iot:Connect` as its own client ID and `iot:Publish` to `cc/<env>/<device>/telemetry`. | Met for dev. |
| One person applies | Only Bui Quang Nam Anh runs `terraform apply`, from one machine, with local state. | Met. |
| Encrypted state backup | Procedure: zip `infra/terraform.tfstate.d` with a password (7-Zip, AES-256), store outside the repo. | **Not yet done.** |
| Cert/key outside state | Certificates are created outside Terraform. Terraform only reads the cert to compute its ID (`infra/cert_id.py`: SHA-256 of the DER) and builds the ARN. Private keys are never read. | Met: see check below. |
| No secrets in Git | `.gitignore` covers `.local/`, `*.tfstate`, `*.tfstate.*`, `*.tfplan`, `.terraform/`, `dist/`. | Met. |

State check on 2026-12-09 after the last apply (18 managed resources):

```text
"PRIVATE KEY" in terraform.tfstate:       False
"BEGIN CERTIFICATE" in terraform.tfstate: False
```

## 2. Resources (dev)

IoT: Things `esp32-01` and `sim-001`, one policy per device, policy and Thing attachments to existing certificates, topic rule `cc_dev_telemetry` (SQL `... FROM 'cc/dev/+/telemetry'`) to SQS with error action to log group `/cc/dev/iot-rule-errors`.

Pipeline: SQS `cc-dev-telemetry` (visibility 60 s, redrive to `cc-dev-telemetry-dlq` after 5 receives, DLQ retention 14 days), Lambda `cc-dev-telemetry-consumer` (python3.11, x86_64, handler `cloud.consumer.lambda_handler`, `ReportBatchItemFailures`), DynamoDB `cc-dev-telemetry` (pk `<env>#<device_id>`, sort key `seq`, TTL `expires_at`), S3 `cc-dev-raw-<account-id>`, CloudWatch log group with 30-day retention.

## 3. Live runs

All runs below are live AWS. The ESP32 run uses physical hardware.

1. **Real device (ESP32 `esp32-01`):** after the Lambda fix (see 4), seq 365–369 arrived in DynamoDB with `complete = true` and matching S3 objects under `raw/env=dev/source=.../device_id=esp32-01/`. Lambda logs show `"status":"COMPLETE"`.
2. **DLQ redrive:** 30 messages (seq 325–364) that failed while the Lambda was broken were moved from `cc-dev-telemetry-dlq` back to `cc-dev-telemetry` with an SQS message move task (status `COMPLETED`, 30/30). Afterwards both queues held 0 messages and all 30 seqs were `complete = true`. Seqs 340 and 349–357 were never in SQS or the DLQ, so they did not reach IoT Core. This is not explained by the cloud side.
3. **Least-privilege device policy:** the old hand-made policy `co3141-dev-policy` was detached from the `esp32-01` certificate, leaving only `cc-dev-esp32-01`. The next sample (seq 379) arrived with `complete = true`.
4. **Simulated device smoke test:** `python scripts/smoke_publish.py <endpoint-prefix>-ats.iot.ap-southeast-2.amazonaws.com 1 25.5` returned PUBACK. DynamoDB `dev#sim-001 / seq 1` became `complete = true`, and S3 got `raw/env=dev/source=simulated/run_id=sim-dev-01/device_id=sim-001/seq=1.json` (384 bytes).

## 4. Problems found and limits

- **Consumer zip crashed at Lambda init** with `TypeError: TypeVar.__init__() got an unexpected keyword argument 'default'` (from `referencing`). The cause was that the zip did not contain `typing_extensions`. When packaging, pip evaluated the dependency marker `python_version < '3.13'` with the host Python (3.14), not the `--python-version 3.11` target. Bui Quang Nam Anh added `typing_extensions` 4.16.0 to the zip. The deployed zip SHA-256 is `9C97E15A335C42280771FE4C1301C78D26784B79F276BDB098FC79B7986CF241`, which differs from the T2.1 evidence. `requirements.txt` now pins `typing-extensions`, and the consumer was redeployed on 2026-12-10 (see below).
- Prod has not been applied. Separation is by construction (workspace + name prefix + per-env ARNs) and has been verified for dev only.
- The encrypted state backup is still to be made (see table).
- Hand-made resources left in the account and not managed by Terraform:
  - unattached policy `co3141-dev-policy`
  - certificate `4b935e71…` (previously on a hand-made `sim-001` Thing, which was deleted)

## 5. Consumer redeploy (2026-12-10, 18:30 UTC)

The consumer code was simplified (schema checks no longer repeated in Python, device list read only from the layer) and the zip rebuilt with pinned packages. `terraform plan` showed `0 to add, 1 to change, 0 to destroy`: only the Lambda code. After `apply`, the smoke test and a repeated message both returned `COMPLETE`, and the DLQ stayed empty. Details and the new SHA-256 are in [T2.1](../T2.1/consumer-artifact.md).
