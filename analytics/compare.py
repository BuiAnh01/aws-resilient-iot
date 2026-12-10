"""T3.5: compare DynamoDB, raw (Athena) and Parquet (Athena) for one closed UTC day.

Usage: python analytics/compare.py <day> <parquet_table>
  e.g. python analytics/compare.py 2026-12-09 telemetry_g001
Part 1: key + hash sets of the three stores. Part 2: the three questions on each path.
"""
import json
import sys
import time

import boto3

DAY, PARQUET = sys.argv[1], "cc_dev." + sys.argv[2]
TABLE = "cc-dev-telemetry"
RESULTS = "s3://cc-dev-raw-265544358082/athena-results/"
DEVICE, SEQ_FROM, SEQ_TO, RUN = "esp32-01", 400, 450, "load"

ddb = boto3.client("dynamodb", region_name="ap-southeast-2")
athena = boto3.client("athena", region_name="ap-southeast-2")


def sql(query):
    """Run one Athena query, wait, return rows (header removed) as lists of strings."""
    qid = athena.start_query_execution(QueryString=query, WorkGroup="primary",
                                       ResultConfiguration={"OutputLocation": RESULTS})["QueryExecutionId"]
    while True:
        status = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
        if status["State"] not in ("QUEUED", "RUNNING"):
            break
        time.sleep(1)
    if status["State"] != "SUCCEEDED":
        sys.exit(f"Athena {status['State']}: {status.get('StateChangeReason')}\n{query}")
    rows = []
    for page in athena.get_paginator("get_query_results").paginate(QueryExecutionId=qid):
        rows += [[c.get("VarCharValue") for c in r["Data"]] for r in page["ResultSet"]["Rows"]]
    return rows[1:]


def raw_of(item):
    return json.loads(item["raw_json"]["S"])


def ddb_pages(op, **kw):
    return [i for page in ddb.get_paginator(op).paginate(TableName=TABLE, **kw) for i in page["Items"]]


# Same SQL text runs on both Athena paths; only the source differs.
SOURCES = {
    "raw": f"(SELECT device_id, run_id, CAST(sample.seq AS bigint) AS seq, sample_hash, "
           f"sample.temperature_c AS temperature_c FROM cc_dev.raw WHERE substr(received_ts, 1, 10) = '{DAY}')",
    "Parquet": f"(SELECT device_id, run_id, seq, sample_hash, temperature_c FROM {PARQUET} WHERE day = '{DAY}')",
}

# ---- Part 1: key + hash
items = [i for i in ddb_pages("scan") if raw_of(i)["received_ts"][:10] == DAY]
sets = {"DynamoDB": {(raw_of(i)["device_id"], int(i["seq"]["N"]), i["sample_hash"]["S"]) for i in items}}
for name, src in SOURCES.items():
    sets[name] = {(d, int(s), h) for d, s, h in sql(f"SELECT device_id, seq, sample_hash FROM {src} t")}

print(f"Part 1: key + hash, day {DAY}, Parquet table {PARQUET}")
for name, keys in sets.items():
    print(f"  {name}: {len(keys)}")
union = set().union(*sets.values())
for name, keys in sets.items():
    for k in sorted(union - keys):
        print(f"  MISSING in {name}: {k}")
print(f"  DynamoDB items with complete=false: {sum(not i['complete']['BOOL'] for i in items)}")

# ---- Part 2: three questions
device = [i for i in ddb_pages("query", KeyConditionExpression="pk = :pk", ScanIndexForward=False,
                               ExpressionAttributeValues={":pk": {"S": f"dev#{DEVICE}"}})
          if raw_of(i)["received_ts"][:10] == DAY]
run = [raw_of(i)["sample"]["temperature_c"] for i in items if raw_of(i)["run_id"] == RUN]
if not device or not run:
    sys.exit(f"Part 2 skipped: no {DEVICE} or run '{RUN}' data on {DAY}")
answers = {"DynamoDB": [
    [(int(device[0]["seq"]["N"]), device[0]["sample_hash"]["S"])],
    [(int(i["seq"]["N"]), i["sample_hash"]["S"]) for i in reversed(device) if SEQ_FROM <= int(i["seq"]["N"]) <= SEQ_TO],
    [(len(run), min(run), max(run), round(sum(run) / len(run), 3))],
]}
for name, src in SOURCES.items():
    q1 = sql(f"SELECT seq, sample_hash FROM {src} t WHERE device_id = '{DEVICE}' ORDER BY seq DESC LIMIT 1")
    q2 = sql(f"SELECT seq, sample_hash FROM {src} t WHERE device_id = '{DEVICE}' "
             f"AND seq BETWEEN {SEQ_FROM} AND {SEQ_TO} ORDER BY seq")
    q3 = sql(f"SELECT count(*), min(temperature_c), max(temperature_c), round(avg(temperature_c), 3) "
             f"FROM {src} t WHERE run_id = '{RUN}'")
    answers[name] = [[(int(s), h) for s, h in q1], [(int(s), h) for s, h in q2],
                     [(int(c), float(lo), float(hi), float(a)) for c, lo, hi, a in q3]]

print("Part 2: three questions")
for n, title in enumerate(["Q1 latest sample", f"Q2 seq {SEQ_FROM}-{SEQ_TO}", f"Q3 run '{RUN}' aggregate"]):
    results = [answers[name][n] for name in answers]
    print(f"  {title}: {'MATCH' if all(r == results[0] for r in results) else 'DIFFER'}")
    for name in answers:
        shown = answers[name][n] if len(answers[name][n]) <= 3 else f"{len(answers[name][n])} rows"
        print(f"    {name}: {shown}")
