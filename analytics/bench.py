"""T3.6: time the three questions on DynamoDB, Athena raw and Athena Parquet, 5 rounds each.

Usage: python analytics/bench.py <day> <parquet_table> <out_dir>
  e.g. python analytics/bench.py 2026-12-09 telemetry_g001 evidence/T3.6
Writes <out_dir>/runs.csv and prints median/min/max per question and path.
Athena result reuse is disabled on every query. The questions are the same as analytics/compare.py.
"""
import csv
import json
import statistics
import sys
import time
from pathlib import Path

import boto3

DAY, PARQUET, OUT = sys.argv[1], "cc_dev." + sys.argv[2], Path(sys.argv[3])
TABLE = "cc-dev-telemetry"
RESULTS = "s3://cc-dev-raw-265544358082/athena-results/"
DEVICE, SEQ_FROM, SEQ_TO, RUN, ROUNDS = "esp32-01", 400, 450, "load", 5

ddb = boto3.client("dynamodb", region_name="ap-southeast-2")
athena = boto3.client("athena", region_name="ap-southeast-2")

SOURCES = {
    "raw": f"(SELECT device_id, run_id, CAST(sample.seq AS bigint) AS seq, sample_hash, "
           f"sample.temperature_c AS temperature_c FROM cc_dev.raw WHERE substr(received_ts, 1, 10) = '{DAY}')",
    "Parquet": f"(SELECT device_id, run_id, seq, sample_hash, temperature_c FROM {PARQUET} WHERE day = '{DAY}')",
}
SQL = [
    "SELECT seq, sample_hash FROM {src} t WHERE device_id = '%s' ORDER BY seq DESC LIMIT 1" % DEVICE,
    "SELECT seq, sample_hash FROM {src} t WHERE device_id = '%s' AND seq BETWEEN %d AND %d ORDER BY seq"
    % (DEVICE, SEQ_FROM, SEQ_TO),
    "SELECT count(*), min(temperature_c), max(temperature_c), round(avg(temperature_c), 3) "
    "FROM {src} t WHERE run_id = '%s'" % RUN,
]


def athena_run(query):
    """Return (rows, engine_ms, scanned_bytes)."""
    qid = athena.start_query_execution(
        QueryString=query, WorkGroup="primary",
        ResultConfiguration={"OutputLocation": RESULTS},
        ResultReuseConfiguration={"ResultReuseByAgeConfiguration": {"Enabled": False}},
    )["QueryExecutionId"]
    while True:
        ex = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
        if ex["Status"]["State"] not in ("QUEUED", "RUNNING"):
            break
        time.sleep(0.2)
    if ex["Status"]["State"] != "SUCCEEDED":
        sys.exit(f"Athena {ex['Status']['State']}: {ex['Status'].get('StateChangeReason')}")
    rows = []
    for page in athena.get_paginator("get_query_results").paginate(QueryExecutionId=qid):
        rows += [[c.get("VarCharValue") for c in r["Data"]] for r in page["ResultSet"]["Rows"]]
    stats = ex["Statistics"]
    return rows[1:], stats["EngineExecutionTimeInMillis"], stats["DataScannedInBytes"]


def normalise(rows):
    """Same shape for every path: Q1/Q2 -> [(seq, hash)], Q3 -> [(count, min, max, avg)]."""
    if rows and len(rows[0]) == 2:
        return [(int(s), h) for s, h in rows]
    return [(int(c), float(lo), float(hi), float(a)) for c, lo, hi, a in rows]


def ddb_items(op, **kw):
    """All pages; returns (items, consumed RCU)."""
    items, rcu = [], 0.0
    for page in ddb.get_paginator(op).paginate(TableName=TABLE, ReturnConsumedCapacity="TOTAL", **kw):
        items += page["Items"]
        rcu += page["ConsumedCapacity"]["CapacityUnits"]
    return items, rcu


def ddb_run(n):
    """Return (result, consumed RCU)."""
    key = {":pk": {"S": f"dev#{DEVICE}"}}
    if n == 0:
        reply = ddb.query(TableName=TABLE, KeyConditionExpression="pk = :pk", ExpressionAttributeValues=key,
                          ScanIndexForward=False, Limit=1, ReturnConsumedCapacity="TOTAL")
        i = reply["Items"][0]
        return [(int(i["seq"]["N"]), i["sample_hash"]["S"])], reply["ConsumedCapacity"]["CapacityUnits"]
    if n == 1:
        items, rcu = ddb_items("query", KeyConditionExpression="pk = :pk AND seq BETWEEN :a AND :b",
                               ExpressionAttributeValues={**key, ":a": {"N": str(SEQ_FROM)}, ":b": {"N": str(SEQ_TO)}})
        return [(int(i["seq"]["N"]), i["sample_hash"]["S"]) for i in items], rcu
    items, rcu = ddb_items("scan")  # baseline: DynamoDB has no key for a run
    raws = [json.loads(i["raw_json"]["S"]) for i in items]
    t = [r["sample"]["temperature_c"] for r in raws if r["run_id"] == RUN and r["received_ts"][:10] == DAY]
    return [(len(t), min(t), max(t), round(sum(t) / len(t), 3))], rcu


rows, expected = [], {}
for rnd in range(1, ROUNDS + 1):
    for n in range(3):
        for path in ("DynamoDB", "raw", "Parquet"):
            start = time.perf_counter()
            if path == "DynamoDB":
                result, rcu = ddb_run(n)
                engine_ms = scanned = ""
            else:
                raw_rows, engine_ms, scanned = athena_run(SQL[n].format(src=SOURCES[path]))
                result, rcu = normalise(raw_rows), ""
            wall_ms = round((time.perf_counter() - start) * 1000)
            expected.setdefault(n, result)  # first answer of this question is the reference
            rows.append({"round": rnd, "question": f"Q{n + 1}", "path": path, "wall_ms": wall_ms,
                         "engine_ms": engine_ms, "scanned_bytes": scanned, "rcu": rcu,
                         "result_ok": result == expected[n]})

OUT.mkdir(parents=True, exist_ok=True)
with open(OUT / "runs.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)

print("| Question | Path | Wall ms median (min-max) | Athena engine ms median | Scanned bytes | DynamoDB RCU | Results OK |")
print("|---|---|---|---|---|---|---|")
for q in ("Q1", "Q2", "Q3"):
    for path in ("DynamoDB", "raw", "Parquet"):
        g = [r for r in rows if r["question"] == q and r["path"] == path]
        wall = [r["wall_ms"] for r in g]
        engine = statistics.median(r["engine_ms"] for r in g) if path != "DynamoDB" else "-"
        scanned = g[0]["scanned_bytes"] if path != "DynamoDB" else "-"
        rcu = g[0]["rcu"] if path == "DynamoDB" else "-"
        ok = sum(r["result_ok"] for r in g)
        print(f"| {q} | {path} | {statistics.median(wall)} ({min(wall)}-{max(wall)}) | {engine} | {scanned} | {rcu} | {ok}/{len(g)} |")
