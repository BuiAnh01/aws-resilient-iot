# Evidence T3.1@base: DynamoDB Key Schema Design & Query Access Patterns

- **Task ID:** `T3.1@base`
- **Owner:** Member B
- **Reviewer:** Member C
- **Handoff To:** Member C (Infra Terraform `T5.1@base`)
- **Status:** `READY`

---

## 1. DynamoDB Key Schema & Table Specification

The telemetry table is designed to support high-throughput, sequential time-series ingestion while strictly avoiding hot partitions and full-table scans.

| Parameter | Specification | Technical Rationale |
| :--- | :--- | :--- |
| **Table Name Pattern** | `<env>-telemetry` (e.g., `dev-telemetry`) | Environment isolation between dev testing and production runs. |
| **Partition Key (PK)** | `pk` (String: `env#device_id`) | Distributes I/O evenly across physical storage partitions per device. Prevents partition hotspots. |
| **Sort Key (SK)** | `seq` (Number: `uint64` integer) | Monotonically increasing sequence allocated by firmware NVS. Wire string is cast to integer to enable numerical range ordering. |
| **TTL Attribute** | `expires_at` (Number: Unix epoch seconds) | Enables native DynamoDB TTL cleanup after 30 days without consuming write capacity units. |
| **Billing Mode** | `PAY_PER_REQUEST` (On-Demand) | Accommodates bursty IoT reconnect catch-up traffic with zero idle cost. |

### Contract Field Categorization (Review Rule Compliance)
- **Mandatory for Persistence:** `pk` and `seq`. If either is missing, the consumer Lambda cannot compute the primary key and drops the message to DLQ.
- **Conditional / Payload Attributes:** `sample_ts` (stored if clock synced), `temperature_c` and `humidity_pct` (stored if status is OK).
- **Audit / Deduplication Attributes:** `sample_hash` (SHA-256 idempotency fingerprint), `complete` (boolean dual-store flag), `stored_at` (UTC timestamp).

---

## 2. The 3 Core Query Access Patterns

Implemented in `cloud/queries.py` using `boto3`:

### Pattern 1: Get Latest N Samples (`get_latest_samples`)
- **Purpose:** Local Viewer / Dashboard real-time telemetry display.
- **Query Mechanism:**
  ```python
  KeyConditionExpression = Key("pk").eq(f"{env}#{device_id}")
  ScanIndexForward = False
  Limit = 10
  ```
- **Complexity:** $O(N)$ with reverse index traversal starting from the highest sequence. Supports native pagination via `LastEvaluatedKey`.

### Pattern 2: Get Sequence Range (`get_sample_range`)
- **Purpose:** Fetch consecutive samples across network outage windows or analytical slices.
- **Query Mechanism:**
  ```python
  KeyConditionExpression = Key("pk").eq(f"{env}#{device_id}") & Key("seq").between(start_seq, end_seq)
  ScanIndexForward = True
  ```
- **Complexity:** $O(K)$ where $K = \text{end\_seq} - \text{start\_seq} + 1$. Chronological ascending sort order.

### Pattern 3: Point Lookup (`get_sample`)
- **Purpose:** Audit single-sample deduplication, idempotency checks, and dual-store reconciliation.
- **Query Mechanism:**
  ```python
  Key = {"pk": f"{env}#{device_id}", "seq": int(seq)}
  ConsistentRead = False
  ```
- **Complexity:** $O(1)$ single-item retrieval.

---

## 3. Offline Verification & Unit Test Evidence

Unit tests in `tests/test_queries.py` validate all 3 access patterns against an in-memory mock table populated with 20 consecutive sample items:

```text
Ran 4 tests in 0.000s

OK
```

### Verified Test Cases:
1. `test_get_latest_samples`: Correctly retrieves samples in descending order (`seq: 20` down to `16`) with proper `LastEvaluatedKey` pagination token.
2. `test_get_sample_range`: Successfully retrieves sequence slice `[5..10]` in chronological order.
3. `test_get_sample_range_invalid`: Confirms validation exception raised if `start_seq > end_seq`.
4. `test_get_sample_point_lookup`: Confirms $O(1)$ point lookup returns exact record when found and `None` when missing.

---

## 4. Terraform Handoff Block for Member C (`T5.1@base`)

Member C can directly transcribe these schema parameters into Terraform (`infra/modules/dynamodb/main.tf`):

```hcl
resource "aws_dynamodb_table" "telemetry" {
  name         = "${var.environment}-telemetry"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "seq"

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "seq"
    type = "N"
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  tags = {
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}
```
