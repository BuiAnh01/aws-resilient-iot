# Tests

```bash
python -m unittest discover -s tests
```

None of these tests need AWS or an ESP32. CI runs them on every push and pull request to `main`.

| Test | Checks |
| --- | --- |
| `test_validation.py` | Envelope and payload rules: schema, size, device, topic, timestamps, `seq` range |
| `test_canonical.py` | The sample hash ignores resend metadata and changes when a value changes |
| `test_idempotency.py` | A resend is accepted once; different content under the same `seq` is a conflict |
| `test_dual_write.py` | An S3 failure halfway through a batch is completed on retry |
| `test_retry_dlq.py` | Only the failed message in a batch is retried |
| `test_logs.py` | The consumer's JSON log lines |
| `test_queries.py` | DynamoDB queries: latest samples, seq range, single sample |
| `test_simulator.py` | The load runner offline: schedule, checkpoint, timeouts, limits |
| `test_firmware_delivery.py` | Compiles `queue.c`, `telemetry.c` and `delivery.c` with gcc and runs `firmware/test_delivery.c`: ACK matching, retries, queue overflow, the 20 s budget; the encoded JSON must pass the validator |
| `test_firmware_sequence.py` | Compiles `sequence.c` with a fake flash store: `seq` across a reboot, the last value, a failed flash write. Also checks the 100-cycle report of `firmware/tools/bench.py` |
| `test_bench_evidence.py` | `firmware/tools/bench.py` on made-up serial logs: WiFi outage, a sample missing from one store, gaps in the log |

The firmware tests need `gcc` on `PATH`. `firmware/support/` holds small stand-ins for the ESP-IDF headers.
