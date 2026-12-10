# Evidence

One folder per task. The task IDs, what each task covers and who owns it are in [`docs/tasks.md`](../docs/tasks.md). Each record states what was checked, when (UTC), on which code and setup, what was expected, what happened, and the limits of the result. Raw data sits next to it: logs, run manifests, query results, screenshots. Failed runs are kept.

| Task | Owner | Evidence | Result |
| --- | --- | --- | --- |
| T0.2 AWS account | Ngo Duc Anh | [T0.2/account-redacted.md](T0.2/account-redacted.md) | Account, region and credit recorded |
| T1.2 WiFi/NTP/MQTT-TLS | Ngo Duc Anh | [T1.2/Tls.md](T1.2/Tls.md) | TLS connect, PUBACK; bad certificate and wrong topic refused |
| T1.5 Wi-Fi outage | Tran Le Tuan Anh | [T1.5/run.md](T1.5/run.md) | 167 s outage, 3 samples queued and sent after reconnect; seq 583 to 586 complete in DynamoDB and S3 |
| T2.1 Consumer artifact | Ngo Duc Anh | [T2.1/consumer-artifact.md](T2.1/consumer-artifact.md) | Zip contents, checks, SHA-256 |
| T2.3 Idempotency | Ngo Duc Anh | [T2.3/idempotency.md](T2.3/idempotency.md) | Resend accepted once; conflict rejected (unit tests) |
| T2.4 Retry and DLQ | Ngo Duc Anh | [T2.4/retry.md](T2.4/retry.md) | Only the failed message is retried (unit test) |
| T3.1 Keys and queries | Ngo Duc Anh | [T3.1/queries.md](T3.1/queries.md) | Key design and three queries (unit tests) |
| T3.2 Raw and canonical | Ngo Duc Anh | [T3.2/canonical.md](T3.2/canonical.md) | Hash stays the same across resends (unit tests) |
| T3.3 Dual write | Ngo Duc Anh | [T3.3/dual-write.md](T3.3/dual-write.md) | Half-done write completed on retry (unit test) |
| T3.4 Parquet generation | Bui Quang Nam Anh | [T3.4/run.md](T3.4/run.md) | 1892 raw objects = 1892 Parquet rows; key+hash check returns 0 rows |
| T3.5 Three-store comparison | Bui Quang Nam Anh | [T3.5/run.md](T3.5/run.md) | DynamoDB, raw and Parquet agree; late data goes to a new Parquet generation |
| T3.6 Query cost and speed | Bui Quang Nam Anh | [T3.6/run.md](T3.6/run.md) | DynamoDB fastest for point queries; Parquet scans about 80 times fewer bytes than raw |
| T4.4 Load runs | Tran Le Tuan Anh | [T4.4/run.md](T4.4/run.md) | 3 × 10 and 3 × 100 sources: 1650/1650 samples in both stores; one failed extra run kept |
| T4.6 Load summary | Bui Quang Nam Anh | [T4.6/run.md](T4.6/run.md) | PUBACK p95 231 ms (10 devices) and 233 ms (100 devices); all samples reconciled |
| T5.1 Terraform dev | Bui Quang Nam Anh | [T5.1/terraform-state.md](T5.1/terraform-state.md) | Dev stack deployed with Terraform; smoke test passed |
| T5.2 Structured logs | Ngo Duc Anh | [T5.2/logs.md](T5.2/logs.md) | JSON log lines, 30-day retention (unit tests) |
| T5.3 Alarms | Bui Quang Nam Anh | [T5.3/run.md](T5.3/run.md) | 4 alarms, each triggered by a real fault and back to OK |
| T5.4 Clean clone, CI, rebuild | Bui Quang Nam Anh | [T5.4/run.md](T5.4/run.md) | CI green; full rebuild in about 4 min; inventory-layer bug found and fixed |
| T5.5 Usage and billing | Bui Quang Nam Anh | [T5.5/run.md](T5.5/run.md) | 0.0212 USD for 2026-12-09 before credit; about 1.09 USD/month for one ESP32 |
| T6.4 Latency and freshness | Bui Quang Nam Anh | [T6.4/run.md](T6.4/run.md) | Publish latency p95 1.80 s, sample age p95 8.0 s: both within target |
