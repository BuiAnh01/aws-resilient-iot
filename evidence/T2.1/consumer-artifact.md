# T2.1 · Lambda consumer package

- **task:** [T2.1](../../docs/tasks.md). Owner Ngo Duc Anh, reviewer Bui Quang Nam Anh.
- **artifact:** `dist/consumer.zip`, built by `scripts/package_lambda.py`
- **artifact SHA-256:** C57D43183090084E713EA15EE9466CAF849BD2E03D2B7275AB6E2CAB7043CAAA, built with Python 3.11.18 and deployed to dev on 2026-12-10 at 18:30 UTC. AWS reports the same hash for the deployed function (`CodeSha256` `xX1DGDCQ…` in base64). Each build stores new file times in the zip, so a rebuild gives a different hash.
- **runtime:** Python 3.11, x86_64, handler `cloud.consumer.lambda_handler`
- **status:** DEPLOYED to dev

## Contents

- `cloud/`: `consumer.py` (SQS batch handler), `validation.py`, `canonical.py` (sample hash), `storage.py` (DynamoDB and S3 writes).
- `contracts/telemetry-v1.schema.json`.
- The packages in `requirements.txt`, as Linux x86_64 wheels.

The device list is not in the zip. Terraform ships `infra/inventory.json` as a Lambda layer at `/opt/inventory.json` and sets `DEVICE_INVENTORY_PATH` to it. The Lambda also needs `APP_ENV`, `DDB_TABLE` and `RAW_BUCKET` (see `infra/pipeline.tf`).

## What the consumer checks

1. The SQS body is at most 16 KiB and the decoded payload is under 2048 bytes.
2. The payload matches the schema. JSON with duplicate keys, `NaN` or `Infinity` is rejected.
3. The device is in the inventory, its client ID matches, and the topic is `cc/{env}/{device_id}/telemetry`.
4. `power_profile` is `simulated` exactly when the inventory says the device is simulated.
5. Timestamps are UTC and end in `Z`; `seq` is at most 2^64 − 1 and unique within the message.

Each SQS message is handled on its own. A failure adds its message ID to `batchItemFailures`, so SQS retries only that message. Storage is described in [T3.3](../T3.3/dual-write.md).

Tests: `tests/test_validation.py` (11 tests) and the storage tests listed in `tests/README.md`.

## Check after deploy (2026-12-10, UTC)

- `smoke_publish.py` as `sim-001`, seq `1796927421`: PUBACK, log line `"status":"COMPLETE"` at 18:30:33, DynamoDB `complete = true` with `stored_ts` 18:30:32.8, one S3 object of 393 bytes.
- The same message sent again: a second `COMPLETE` line at 18:30:45, still one S3 object, `stored_ts` unchanged.
- DLQ: 0 messages.
