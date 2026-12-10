# T3.1 · DynamoDB keys and queries

- **task:** [T3.1](../../docs/tasks.md). Owner Ngo Duc Anh, reviewer Bui Quang Nam Anh.
- **code:** `cloud/queries.py`; table in `infra/pipeline.tf`
- **status:** READY

| Attribute | Type | Why |
| --- | --- | --- |
| `pk` (partition key) | String `{env}#{device_id}` | Keeps environments and devices apart |
| `seq` (sort key) | Number | Range queries in `seq` order |
| `expires_at` | Number, Unix seconds | DynamoDB TTL deletes rows after 30 days |

The table is on-demand (`PAY_PER_REQUEST`), which suits a load that is idle most of the time and bursts when a device catches up. Each row also holds `sample_hash`, `complete`, `stored_ts`, `raw_key` and the raw JSON.

The three queries all use the key, never a scan:

| Query | DynamoDB call |
| --- | --- |
| Latest N samples of a device | `Query pk = :pk`, `ScanIndexForward = false`, `Limit = N` |
| Samples with `seq` between a and b | `Query pk = :pk AND seq BETWEEN :a AND :b` |
| One sample | `GetItem (pk, seq)` |

Results follow `LastEvaluatedKey` across pages. Tests: `tests/test_queries.py`, 4 tests, OK. The timing of these queries on AWS is in [T3.6](../T3.6/run.md).
