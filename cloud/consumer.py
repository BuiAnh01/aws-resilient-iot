"""AWS Lambda SQS Consumer with batch failure isolation and structured logging."""

from datetime import UTC, datetime
from functools import lru_cache
import json
import os
from pathlib import Path
from cloud.storage import AwsStore, make_row, persist
from cloud.validation import load_inventory_devices, parse_utc_timestamp, validate_body


def process_event(event, store, devices, env, clock=None, emit=None):
  """Process an SQS event containing one or more records."""
  clock = clock or (lambda: datetime.now(UTC))
  emit = emit or (
      lambda record: print(json.dumps(record, separators=(",", ":")))
  )
  failures = []

  for record in event.get("Records", []):
    message_id = record["messageId"]
    try:
      payload, identity, received = validate_body(record["body"], devices, env)
      for sample in payload["samples"]:
        candidate = make_row(payload, sample, identity, received, clock())
        persist(store, candidate, clock())

      # Structured CloudWatch log
      emit({
          "env": env,
          "run_id": identity["run_id"],
          "device_id": identity["device_id"],
          "seq": [s["seq"] for s in payload["samples"]],
          "message_id": message_id,
          "status": "COMPLETE",
          "error": None,
      })
    except Exception as exc:
      # Isolate failure: only retry the failed SQS record
      failures.append({"itemIdentifier": message_id})
      emit({
          "env": env,
          "message_id": message_id,
          "status": "RETRY",
          "error": type(exc).__name__,
      })

  return {"batchItemFailures": failures}


@lru_cache(maxsize=1)
def _init_runtime():
  import boto3
  from botocore.config import Config

  env = os.environ.get("APP_ENV", "dev")
  inventory_path = Path(
      os.environ.get("DEVICE_INVENTORY_PATH", "config/inventory.json")
  )
  devices = load_inventory_devices(
      json.loads(inventory_path.read_text("utf-8")), env
  )

  config = Config(
      connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 2}
  )
  table = boto3.resource("dynamodb", config=config).Table(
      os.environ["DDB_TABLE"]
  )
  s3_client = boto3.client("s3", config=config)
  store = AwsStore(table, s3_client, os.environ["RAW_BUCKET"])
  return env, devices, store


def lambda_handler(event, context):
  """AWS Lambda entry point."""
  env, devices, store = _init_runtime()
  return process_event(event, store, devices, env)