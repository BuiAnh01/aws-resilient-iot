# Infrastructure · Deployment and operations

## Purpose

C owns IAM/service gates, Terraform, CI, metrics/alarms, dev rebuilds and handoff. B owns account/Budgets and supports access work. The Terraform for the core pipeline (T5.1) is in this folder; see [Deploy dev](#deploy-dev-t51).

## Before starting

Check actual account, region, permissions, credit, service availability and quotas. Learn roles/policies, Terraform state, CI and why a plan is not a deployment. Agree on B's schema/artifact and A/B's configuration needs. Do not assume credits or a free tier cover usage.

## Suggested first steps

1. Verify individual access/MFA and cost visibility; record passed and blocked service gates.
2. List the minimum resources for the chosen data flow and which principal needs each permission.
3. Draft infrastructure for one small end-to-end slice; review before creating dev resources.
4. Add CI after local build/test commands exist. Derive metrics/alarms from controlled, real failures.

Possible files include `main.tf`, `variables.tf` and `outputs.tf`. Add CI under `.github/workflows/` when implementation is ready; neither files nor that directory need to exist initially.

## Outputs and verification

Build P0 from a clean clone and rebuild real dev infrastructure with the actual consumer artifact. Record elapsed time and manual steps. Deliver non-secret endpoint/resource configuration, fault-triggered alarm history and a cleanup procedure. The current scope targets ALARM within five minutes; phone delivery is deferred. Keep state, certificates, private keys and credentials outside Git; do not place private keys in Terraform state. A plan alone does not verify a rebuild.

## Deploy dev (T5.1)

What it creates, per environment (`cc-dev-*` / `cc-prod-*`):

| File | Resources |
| --- | --- |
| `iot.tf` | Thing and least-privilege policy (own client ID, own topic) attached to each device's existing certificate; IoT Rule `cc/{env}/+/telemetry` → SQS with a CloudWatch Logs error action |
| `pipeline.tf` | SQS queue + DLQ (5 receives), Lambda consumer from `dist/consumer.zip` with `ReportBatchItemFailures`, DynamoDB (`pk`, `seq`, TTL `expires_at`), S3 raw bucket, 30-day log groups, scoped IAM roles |
| `outputs.tf` | IoT endpoint, managed devices, queue/table/bucket/Lambda names |

Dev and prod are separated by Terraform workspace: the workspace name is the environment, each workspace has its own state file, and every resource name and IAM policy is scoped to that environment. Only one person applies. State stays local (`terraform.tfstate.d/`, ignored by Git); back it up encrypted after each apply.

### Inputs

- `infra/inventory.json`: reviewed, non-secret device list. Terraform ships the entries of the current environment to the Lambda as a layer (`/opt/inventory.json`), so the consumer trusts exactly this list (it rejects the whole list if any entry has another `env`); the inventory inside the zip is not used. Simulator cohorts are added with `python scripts/provision_sim.py <cohort.json>` (creates one certificate per device under `.local/`).
- `dist/consumer.zip`: B's artifact. Entry point `cloud.consumer.lambda_handler`, runtime `python3.11` x86_64, see `evidence/T2.1/consumer-artifact.md`. It must contain `typing_extensions` or the Lambda crashes at init (see `evidence/T5.1/terraform-state.md`). `dist/` is not in Git: in a clean clone build it with `python scripts/package_lambda.py` run by Python 3.11, so `typing_extensions` is included (see `evidence/T5.4/run.md`).
- Certificates, outside Git (`.local/` is ignored):

  ```text
  .local/certs/
    root_ca.pem               Amazon Root CA 1
    esp32-01/device_cert.crt  certificate already registered in AWS IoT
    esp32-01/private.key
    sim-001/...               optional, same layout, for the smoke test
  ```

  Certificates are created outside Terraform (console or `aws iot create-keys-and-certificate`), so neither the certificate nor the key enters state. Terraform manages only the inventory devices that have a `device_cert.crt`; `cert_id.py` computes the certificate ID (SHA-256 of the DER certificate) to attach the policy and Thing. A Thing with the same name created earlier by hand must be deleted first.

### Commands

`terraform validate` passes with Terraform 1.17.3, AWS provider 6.75.0 and external provider 2.4.2 (pinned in `.terraform.lock.hcl`). Python must be on `PATH`.

```bash
cd infra
terraform init
terraform workspace select -or-create dev
terraform plan -out dev.tfplan
terraform apply dev.tfplan
terraform output
```

### Smoke test

Needs `sim-001` certificate files and the dev deployment.

```bash
pip install -r requirements-dev.txt
python scripts/smoke_publish.py "$(terraform -chdir=infra output -raw iot_endpoint)"
```

Expected: a `COMPLETE` log line in `/aws/lambda/cc-dev-telemetry-consumer`, an item with `pk = dev#sim-001` and `complete = true` in DynamoDB, one object under `raw/` in S3, and an empty DLQ. Passing an existing `seq` (and optionally a different temperature) exercises the duplicate and conflict paths.

### Cleanup

`terraform destroy` in the same workspace. The dev bucket is emptied automatically. Certificates created outside Terraform are kept.
