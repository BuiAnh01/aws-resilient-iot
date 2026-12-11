# T5.2 · Structured logs

- **task:** [T5.2](../../docs/tasks.md). Owner Ngo Duc Anh, reviewer Bui Quang Nam Anh.
- **code:** `cloud/consumer.py`; log group retention in `infra/pipeline.tf`
- **status:** READY

The consumer writes one JSON line per SQS message, so CloudWatch metric filters can read the fields directly.

Success, after every sample of the message is in both stores:

```json
{"env":"dev","run_id":"run-01","device_id":"esp32-01","seq":["101","102"],"message_id":"97e682d3-...","status":"COMPLETE","error":null}
```

Failure, when validation or a store write fails:

```json
{"env":"dev","message_id":"d41d8cd9-...","status":"RETRY","error":"InvalidMessage"}
```

The lines hold no certificate, key or raw payload, and no measured values. The log group keeps 30 days.

Tests: `tests/test_logs.py`, 2 tests, OK. The alarms built on these lines (`{ $.status = "RETRY" }` and the ESP32 `COMPLETE` count) are in [T5.3](../T5.3/run.md).
