# T6.4 · Latency and freshness

Status: DONE. Date: 2026-12-10 (times in UTC). Operator: C.

Thresholds are from the team's project brief v1.4, page 11.

| Requirement | Threshold | Result |
| --- | --- | --- |
| NFR-01 publish → IoT Rule | p95 ≤ 5 s, normal load, synced clock only | **PASS**: p95 1.80 s, n = 160 |
| NFR-02 sample age at storage | p95 ≤ 90 s, normal conditions | **PASS**: p95 8.0 s, n = 160 |

## 1. Data

- Device `esp32-01` (real ESP32, 1 sample/min), raw objects in `s3://cc-dev-raw-265544358082/raw/`, read with Athena. No new run was made: these samples already went through the real pipeline.
- Stored: 229 samples, seq 325–627. 200 of them are `SYNCED`, 29 are `UNSYNCED`.
- Only `SYNCED` samples are used, as NFR-01 requires a valid clock. `UNSYNCED` samples have no valid `sample_ts`.

Time stamps used per sample:

| Name | Field | Clock |
| --- | --- | --- |
| `measured` | `sample.sample_ts` | ESP32 (NTP), whole seconds |
| `published` | `first_publish_ts` | ESP32 (NTP), whole seconds |
| `rule_received` | `received_ts` | AWS IoT Rule `timestamp()`, milliseconds |
| `stored` | S3 `"$file_modified_time"` of the raw object | AWS S3, whole seconds |

- NFR-01 = `rule_received − published`.
- NFR-02 = `stored − measured`.
- A sample is **catch-up** when `published − measured > 60 s`: it was held on the device, for example while the network was down or the ESP32 was unplugged (T5.3). Catch-up samples are reported but not used for PASS/FAIL ("normal conditions").

## 2. Excluded period: the T5.1 consumer crash

The first query gave NFR-02 p95 = 2122 s for normal samples.

- Cause: on 2026-12-09, samples seq 327–358 were measured at 08:19–08:50 and reached the IoT Rule 1–2 s later, but were stored only at 09:04:13.
- DynamoDB `created_epoch` of seq 330 confirms 09:04:13.
- In that window the consumer log has 158 init failures importing `referencing.typing`. This is the missing `typing_extensions` crash from T5.1 (`evidence/T5.1/terraform-state.md`). The samples waited in SQS until the fixed zip was deployed, and none were lost.

This is a deployment fault, not a normal condition. The PASS/FAIL rows use only samples measured from 2026-12-09T09:04:13Z on.

## 3. Query and results

Table (same folder as `cc_dev.raw`, with the time fields that table lacks):

```sql
CREATE EXTERNAL TABLE cc_dev.raw_times (device_id string, first_publish_ts string, received_ts string,
  sample struct<seq:string, clock_quality:string, sample_ts:string>)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://cc-dev-raw-265544358082/raw/';
```

Query:

```sql
WITH times AS (
  SELECT from_iso8601_timestamp(sample.sample_ts) AS measured,
         from_iso8601_timestamp(first_publish_ts) AS published,
         from_iso8601_timestamp(received_ts)      AS rule_received,
         "$file_modified_time"                    AS stored
  FROM cc_dev.raw_times
  WHERE device_id = 'esp32-01' AND sample.clock_quality = 'SYNCED'
    AND sample.sample_ts >= '2026-12-09T09:04:13Z'  -- after the T5.1 consumer fix
),
t AS (
  SELECT date_diff('millisecond', published, rule_received) / 1000.0 AS publish_to_rule_s,
         date_diff('millisecond', measured, stored) / 1000.0         AS age_at_storage_s,
         date_diff('second', measured, published) > 60               AS catch_up
  FROM times
)
SELECT catch_up, count(*) AS n,
       approx_percentile(publish_to_rule_s, 0.95) AS nfr01_p95, max(publish_to_rule_s) AS nfr01_max,
       approx_percentile(age_at_storage_s, 0.95)  AS nfr02_p95, max(age_at_storage_s)  AS nfr02_max
FROM t
GROUP BY catch_up;
```

| Query | Query ID | Scanned | Engine time |
| --- | --- | --- | --- |
| Create table | `8c749e53-8094-40f7-9be7-4dc0cd0dd76d` | 0 B | 347 ms |
| Without the exclusion (section 2) | `0a3ebe72-5633-41f9-9ef7-b1a677c7cfe7` | 720,342 B | 1584 ms |
| Final, as above | `a74c72c0-4c00-404c-b018-4cd35df38449` | 720,342 B | 1129 ms |

| Group | n | NFR-01 p95 | NFR-01 max | NFR-02 p95 | NFR-02 max |
| --- | --- | --- | --- | --- | --- |
| Normal (`catch_up = false`) | 160 | 1.80 s | 4.557 s | 8.0 s | 194.0 s |
| Catch-up (`catch_up = true`) | 3 | 1.859 s | 1.859 s | 126.0 s | 126.0 s |
| Without the exclusion, normal | 197 | 1.93 s | 4.557 s | 2122.0 s | 2662.0 s |

The slowest normal samples for NFR-02:
- seq 436–438 (measured 2026-12-09 10:02–10:04, stored 10:05:25–26: up to 194 s);
- seq 584–585 (2026-12-10 07:24–07:25, published about 2 min late; cause not investigated).

The cause of the 10:05 delay was not investigated. It is inside the normal group and the p95 still passes.

## 4. Method and limits

- **Percentile:** `approx_percentile` (Athena), an approximation with a rank error of about 1 %, i.e. a few samples at n = 160. The results (1.8 s and 8.0 s) are far from the thresholds (5 s and 90 s), so this cannot change PASS/FAIL.
- **Resolution:** `first_publish_ts`, `sample_ts` and `stored` have whole-second resolution. NFR-01 can be overstated by up to 1 s, never understated. NFR-02 is ± 1 s.
- **Two clocks:** the ESP32 (NTP) and AWS clocks are compared. A clock offset of a few hundred ms adds directly to NFR-01.
- **Storage time:** `stored` is the time the raw object was written. The consumer marks the DynamoDB item `complete` just after, within the same invocation.
- **Display:** NFR-02 says "at storage and display". There is no display in this system, so only storage is measured.
- **Scope:** one ESP32, the user's home/4G networks, samples from 2026-12-09 08:19 to 2026-12-10 08:17 with long gaps. The data includes the T5.3 unplug tests (catch-up or lost samples) and the load tests of T4.4 (other devices, same pipeline).
