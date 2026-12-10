"""Check every sample a runner generated against DynamoDB and S3 (key + hash, not just counts).

Usage: python scripts/reconcile.py .local/simulator/<run-dir> [table]
Prints one line per problem, then a summary. Exit code 0 only when every sample is complete in both stores.
"""
import json
import sys
from pathlib import Path

import boto3

run_dir = Path(sys.argv[1])
table = sys.argv[2] if len(sys.argv) > 2 else "cc-dev-telemetry"
ledger = [json.loads(line) for line in (run_dir / "generated.jsonl").read_text(encoding="utf-8").splitlines()]

ddb = boto3.client("dynamodb", region_name="ap-southeast-2")
s3 = boto3.client("s3", region_name="ap-southeast-2")
account = boto3.client("sts", region_name="ap-southeast-2").get_caller_identity()["Account"]
bucket = f"cc-{ledger[0]['env']}-raw-{account}"  # same naming as infra/pipeline.tf

rows = {}
keys = [{"pk": {"S": f"{g['env']}#{g['device_id']}"}, "seq": {"N": g["seq"]}} for g in ledger]
for i in range(0, len(keys), 100):
    request = {table: {"Keys": keys[i:i + 100]}}
    while request:
        reply = ddb.batch_get_item(RequestItems=request)
        for item in reply["Responses"][table]:
            rows[(item["pk"]["S"], item["seq"]["N"])] = item
        request = reply.get("UnprocessedKeys")

ok = 0
for g in ledger:
    item = rows.get((f"{g['env']}#{g['device_id']}", g["seq"]))
    where = f"{g['device_id']} seq={g['seq']}"
    if item is None:
        print(f"MISSING in DynamoDB: {where}")
    elif item["sample_hash"]["S"] != g["sample_hash"]:
        print(f"HASH MISMATCH: {where}")
    elif not item["complete"]["BOOL"]:
        print(f"INCOMPLETE (complete=false): {where}")
    else:
        try:
            s3.head_object(Bucket=bucket, Key=item["raw_key"]["S"])
            ok += 1
        except s3.exceptions.ClientError:
            print(f"MISSING in S3: {where}")

print(f"{ok}/{len(ledger)} samples complete in DynamoDB and S3 with matching hash")
sys.exit(0 if ok == len(ledger) else 1)
