# Contracts

The message format that the firmware, the simulator and the Lambda consumer all follow.

| File | Contents |
| --- | --- |
| `telemetry-v1.schema.json` | JSON Schema of one MQTT message: device, boot, publish time and 1 to 6 samples |
| `telemetry-example.json` | A valid message with one sample |
| `telemetry.h` | C type of one sample in the firmware, plus the queue size (20) and batch size (6) |
| `canonical-cases.json` | Cases for the sample hash, used by `tests/test_canonical.py` |

Each sample has a `seq` sent as a string, because a 64-bit number does not fit in a JSON number without losing precision. Values are `null` when the read failed (`status: READ_ERROR`), and `sample_ts` is `null` when the device clock was not set yet (`clock_quality: UNSYNCED`). The schema rejects any other combination.

The sample hash covers `device_id` and the six sample fields, but not `boot_id` or `publish_ts`. A sample resent after a reboot therefore keeps its hash, and the consumer can tell a resend from a conflict.
