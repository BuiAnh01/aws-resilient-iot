-- T3.4: run by hand after the UTC day is closed and reconciled.
-- Rerun or late data: new table + new prefix (g002, gen=002). Athena refuses a non-empty prefix.

-- 1. Raw table: one JSON object per sample under raw/.
CREATE DATABASE IF NOT EXISTS cc_dev;

CREATE EXTERNAL TABLE cc_dev.raw (
  env string,
  source string,
  run_id string,
  device_id string,
  sample struct<seq:string, temperature_c:double, humidity_pct:double>,
  sample_hash string,
  received_ts string
)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
LOCATION 's3://cc-dev-raw-265544358082/raw/';

-- 2. Raw -> Parquet for the closed day, partitioned by day/source (partition columns last).
CREATE TABLE cc_dev.telemetry_g001
WITH (
  format = 'PARQUET',
  external_location = 's3://cc-dev-raw-265544358082/parquet/gen=001/',
  partitioned_by = ARRAY['day', 'source']
) AS
SELECT env, device_id, run_id,
       CAST(sample.seq AS bigint) AS seq,
       sample_hash,
       sample.temperature_c, sample.humidity_pct,
       received_ts,
       substr(received_ts, 1, 10) AS day,
       source
FROM cc_dev.raw
WHERE substr(received_ts, 1, 10) = '2026-12-09';

-- 3. Check: raw and Parquet have the same key + hash. Expect 0 rows.
SELECT r.device_id, r.seq, p.device_id AS p_device, p.seq AS p_seq
FROM (SELECT device_id, CAST(sample.seq AS bigint) AS seq, sample_hash
      FROM cc_dev.raw WHERE substr(received_ts, 1, 10) = '2026-12-09') r
FULL OUTER JOIN cc_dev.telemetry_g001 p
  ON r.device_id = p.device_id AND r.seq = p.seq AND r.sample_hash = p.sample_hash
WHERE r.device_id IS NULL OR p.device_id IS NULL;

-- Log of later generations (T3.5 late-data test, day 2026-12-10). Same as step 2, only
-- table name, prefix and day change. Check each one with: python analytics/compare.py <day> <table>
--   g002: CREATE TABLE cc_dev.telemetry_g002 ... external_location = '.../parquet/gen=002/' ... = '2026-12-10'
--   g003: CREATE TABLE cc_dev.telemetry_g003 ... external_location = '.../parquet/gen=003/' ... = '2026-12-10'
--         (after the 2 late samples arrived)
