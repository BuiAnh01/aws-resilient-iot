# Evidence T5.5/T5.6@base: Usage, billing and cost estimate

- **producer_task:** T5.5@base and T5.6@base, done together (owner Member C).
- **date:** 2026-12-10. Billing day analysed: **2026-12-09 (UTC)**. It is the busiest day so far: the six T4.4 load runs plus the ESP32 sending all day.
- **sources:**
  - Cost Explorer: console screenshots `before-credit.png` (Group by: Usage type) and `after-credit.png` (Group by: Charge type), plus the same query in the CLI for exact amounts (`aws ce get-cost-and-usage`, filter `RECORD_TYPE = Usage`, group by service and usage type). The console rounds to whole cents.
  - CloudWatch metrics for the same UTC day (our own counters).
- **status:** DONE, waiting for review. Not done: the permission-violation test (team decision; wrong-certificate tests are in T4.5).

## 1. Billing for 2026-12-09

| Charge type | USD |
|---|---|
| Usage (before credits) | 0.0212 |
| Credit | −0.0212 |
| Tax | 0.00 |
| **Paid** | **0.00** |

The account is on the AWS Free plan with credits (budget "My Cost Budget Free Plan", 200 USD). All usage was covered by credits. **0 USD is not the design cost**: the real usage cost is in the table below.

## 2. Usage, price and cost per item (before credits)

Unit price = cost ÷ quantity from Cost Explorer, i.e. the rate actually charged in ap-southeast-2. "0" means the usage fell inside the free tier.

| Service | Usage type | Billed quantity | Our counter (CloudWatch) | Unit price (USD) | Cost (USD) |
|---|---|---|---|---|---|
| IoT Core | Messages | 3,750 | 1,964 `PublishIn.Success` | 1.20 / million | 0.004500 |
| IoT Core | RulesTriggered | 1,905 | 1,905 `RulesExecuted` | 0.18 / million | 0.000343 |
| IoT Core | ActionsExecuted | 1,905 | 1,905 rule SQS action `Success` | 0.18 / million | 0.000343 |
| IoT Core | ConnectionMinutes | 2,096 | (T4.4 runner: 1,153 for the six counted runs) | 0.096 / million | 0.000201 |
| IoT Core | Registry/Shadow operations | 665 | (Terraform/provisioning of 100 Things) | 1.50 / million | 0.000998 |
| SQS | Requests | 18,840 | 1,944 sent, 2,124 received, **14,590 empty receives**, 1,902 deleted | free tier | 0 |
| Lambda | Requests | 2,098 | 2,098 `Invocations` | free tier | 0 |
| Lambda | GB-seconds | 76.19 | 74.24 (297 s total duration × 0.25 GB) | free tier | 0 |
| DynamoDB | WriteRequestUnits | 3,880 | 3,880 `ConsumedWriteCapacityUnits` | 0.71 / million | 0.002755 |
| DynamoDB | ReadRequestUnits | 1,687.5 | 1,687.5 `ConsumedReadCapacityUnits` | 0.1425 / million | 0.000240 |
| S3 | Requests-Tier1 (PUT/LIST) | 1,953 + 1 | ≈ 1,892 raw objects written | 5.50 / million | 0.010747 |
| S3 | Requests-Tier2 (GET/HEAD) | 2,365 | (`reconcile.py` HEAD per sample, 1,650+) | 0.44 / million | 0.001041 |
| Glue, CloudWatch, SNS, data transfer, storage | – | small | – | free tier | ≈ 0 |
| **Total** | | | | | **0.021167** |

## 3. Why billing and our counters differ

- **Match exactly:**
  - IoT rule executions, IoT actions, Lambda requests and DynamoDB read/write units are the same numbers on both sides.
  - Lambda GB-seconds are 2.6 % higher in billing than our duration sum. Billing rounds every invocation up and adds start-up time.
- **SQS polling:** 14,590 of the 18,840 SQS requests (77 %) are **empty receives**. The Lambda trigger polls the queue all the time, also when no data arrives. So the SQS request count does not depend on the number of samples. Billed SQS requests are mostly SendMessage + ReceiveMessage (empty and not empty) + DeleteMessage calls.
- **Retries:** 2,124 messages were received but only 1,902 deleted: 222 extra receives. These are retries of messages that failed, mainly the conflict test messages (5 receives each before the DLQ).
- **DynamoDB writes ≈ 2 per sample:** the consumer writes the item (`complete = false`) and then sets `complete = true` after S3. 1,892 samples → 3,880 write units.
- **IoT Messages (3,750) are about twice the published messages (1,964):** the difference (1,786) is close to the number of connects (1,744), because the load runner connects again for every slot. **This is an inference and not verified** against the AWS billing definition.
- **59 more publishes than rule executions** (1,964 vs 1,905): messages published on topics that do not match the rule (team test topics). Not investigated further.
- **The single biggest item is S3 PUT requests (51 % of the cost),** because the design stores **one raw object per sample**.

## 4. Estimate: one ESP32 for a month (before free tier and credits)

Assumption: 1 device, 1 sample per minute → 43,200 samples per month. Prices from section 2. Rates under the free tier use the public price list (the reference prices of the project brief; region rate not checked) and are marked "ref".

| Item | Monthly quantity | Cost (USD) |
|---|---|---|
| IoT messages (≈ 2 per sample, as measured) | 86,400 | 0.104 |
| IoT rule + action | 2 × 43,200 | 0.016 |
| IoT connection minutes | 43,200 | 0.004 |
| SQS requests: polling (≈ 14,600/day) + ≈ 3 per sample | ≈ 570,000 | 0.23 (ref 0.40 / million) |
| Lambda requests + GB-seconds (0.036 GB-s per call, measured) | 43,200 / 1,570 | 0.035 (ref) |
| DynamoDB writes (2 per sample) | 86,400 | 0.061 |
| S3 PUT (1 per sample) | 43,200 | 0.238 |
| CloudWatch alarms | 4 | 0.40 (ref 0.10 per alarm) |
| **Total** | | **≈ 1.09 per month** |

- This is far below the project limits: review at 10 USD and stop at 15 USD before credits.
- About 60 % of the total is S3 PUT, CloudWatch alarms and SQS polling. None of these grows with the amount of data in the same way as the samples.
- Batching several samples into one raw object would cut the largest per-sample cost.
- The load test (1,650 messages) cost far below 1 cent per run level.

## 5. Limits

- One day of billing only. Cost Explorer may still change a little for 2026-12-09, which is about 24 h after the end of the day.
- Free tier hides the real price of SQS, Lambda, CloudWatch and SNS. Those lines use the reference prices.
- SNS usage on that day (8 requests) is not from this project; topic `Motor_Overheat_Alerts` belongs to another workload in the account.
- No permission-violation test and no IAM Policy Simulator check.
