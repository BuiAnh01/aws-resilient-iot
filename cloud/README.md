# Cloud

Python code that runs in the Lambda consumer, plus a local viewer. Terraform deploys the consumer (see `infra/README.md`).

| File | Role |
| --- | --- |
| `consumer.py` | Lambda entry point `cloud.consumer.lambda_handler`. Handles one SQS batch and returns the failed message IDs, so only those are retried |
| `validation.py` | Checks the Rule envelope, the payload schema, the device inventory and the topic |
| `canonical.py` | SHA-256 of the fields that define a sample, used to tell a resend from a conflict |
| `storage.py` | Writes DynamoDB and S3 so that a retry completes a half-finished write |
| `viewer.py` | Prints the 10 latest stored samples of one device, refreshing every 10 s |
| `queries.py` | The three DynamoDB queries: latest samples, seq range, one sample |

## How one message is stored

For each sample in the message, `storage.persist`:

1. puts the DynamoDB row with `complete = false`, only if `(pk, seq)` does not exist yet. If it exists with a different `sample_hash`, the sample is a conflict;
2. puts the raw JSON in S3 at `raw/env=…/source=…/run_id=…/device_id=…/seq=N.json`, only if the object does not exist yet;
3. sets `complete = true`.

If the Lambda stops between two steps, SQS delivers the message again and the same steps finish the job. A resend with the same content changes nothing. Messages that keep failing move to the DLQ after 5 receives.

The consumer logs one JSON line per message, for example:

```json
{"env":"dev","run_id":"esp32-dev-01","device_id":"esp32-01","seq":["627"],"message_id":"…","status":"COMPLETE","error":null}
```

A failed message has `"status":"RETRY"` and the exception name in `error`. The `cc-dev-consumer-retry` alarm counts these lines.

## Viewer

```bash
python -m cloud.viewer --table cc-dev-telemetry --device esp32-01          # refresh every 10 s
python -m cloud.viewer --table cc-dev-telemetry --device esp32-01 --once   # print once
```

It shows only rows with `complete = true`, with four UTC times per sample: measured on the device, received by the IoT Rule, stored, and displayed. `measured_utc` reads `UNSYNCED` when the device clock was not set yet.

## Tests

The consumer tests run without AWS: `storage.MemoryStore` stands in for DynamoDB and S3. See `tests/README.md`.
