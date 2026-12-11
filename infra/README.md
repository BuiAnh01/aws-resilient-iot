# Infrastructure

Terraform for one environment of the pipeline. The Terraform workspace name is the environment: workspace `dev` creates resources named `cc-dev-*`, with its own state file. State stays on the machine that applies (`infra/terraform.tfstate.d/`, ignored by Git), so only one person applies, and the state is backed up encrypted after each apply.

| File | Creates |
| --- | --- |
| `main.tf` | Providers, tags, the device list, and a check that blocks the `default` workspace |
| `iot.tf` | One Thing and one policy per device (own client ID, own topic only); the IoT Rule `cc/{env}/+/telemetry` → SQS, with failures logged to CloudWatch |
| `pipeline.tf` | SQS queue and DLQ (after 5 receives), Lambda consumer, DynamoDB table (`pk`, `seq`, 30-day TTL), S3 raw bucket, 30-day log groups, IAM roles limited to these resources |
| `alarms.tf` | 4 CloudWatch alarms, explained in `docs/runbooks/alarms.md` |
| `outputs.tf` | IoT endpoint, device list, queue, table, bucket and Lambda names |
| `cert_id.py` | Computes a certificate ID from the `.crt` file, so Terraform never reads a private key |

## Inputs

**Device list:** `infra/inventory.json` holds public fields only (`device_id`, `env`, `source`, `run_id`). Terraform ships the entries of the current environment to the Lambda as a layer at `/opt/inventory.json`, so the consumer accepts exactly these devices. `scripts/provision_sim.py` adds simulator devices to this file (see `simulator/README.md`).

**Certificates:** created outside Terraform, in the AWS IoT console or with `aws iot create-keys-and-certificate`, so neither the certificate nor the key enters the state. Put them under `.local/` (ignored by Git):

```text
.local/certs/
  root_ca.pem               Amazon Root CA 1
  esp32-01/device_cert.crt  certificate registered in AWS IoT
  esp32-01/private.key
  sim-001/...               same layout, used by the smoke test
```

Terraform manages only the devices in `inventory.json` that have a `device_cert.crt`. A Thing with the same name created earlier by hand must be deleted first.

**Lambda zip:** `dist/` is not in Git, so build `dist/consumer.zip` first:

```bash
python scripts/package_lambda.py
```

The script prints the zip's SHA-256. Record it when you deploy: each build gives a different hash.

## Deploy dev

Needs Terraform 1.17; the providers are pinned in `.terraform.lock.hcl`. Python must be on `PATH` for `cert_id.py`. Use AWS credentials for the target account, for example `export AWS_PROFILE=<profile>`.

```bash
cd infra
terraform init
terraform workspace select -or-create dev
terraform plan -out dev.tfplan
terraform apply dev.tfplan
terraform output
```

A first apply creates about 25 resources for one device. Adding a device adds 4 (Thing, policy, two attachments) and updates the inventory layer and the Lambda. If a plan destroys anything else, stop and check before applying.

## Smoke test

Send one simulated sample as `sim-001`:

```bash
pip install -r requirements-dev.txt
python scripts/smoke_publish.py "$(terraform -chdir=infra output -raw iot_endpoint)"
```

It prints `PUBACK received: device=sim-001 seq=…`. Within a few seconds you should see:

- a `"status":"COMPLETE"` line in log group `/aws/lambda/cc-dev-telemetry-consumer`;
- a DynamoDB item with `pk = dev#sim-001` and `complete = true`;
- one new object under `raw/` in the S3 bucket;
- 0 messages in the DLQ.

Run it again with the printed seq to test a resend (nothing new is stored), or with the same seq and a different temperature to test a conflict (the message is retried, then lands in the DLQ):

```bash
python scripts/smoke_publish.py <endpoint> <seq> 30.0
```

## Remove

```bash
terraform -chdir=infra destroy
```

The dev bucket is emptied automatically (`force_destroy` is on only for `dev`). Certificates, which live outside Terraform, are kept: deactivate and delete them in AWS IoT if they are no longer needed.
