"""Storage persistence layer with dual-store idempotency and partial recovery."""

from copy import deepcopy
from datetime import datetime
import json
from typing import Any, Dict, Tuple
from botocore.exceptions import ClientError
from cloud.canonical import compute_sample_hash

RETENTION_SECONDS = 30 * 24 * 60 * 60  # TTL 30 days


class Conflict(ValueError):
  """Raised when a business key (device_id, seq) is reused with different contents."""

  pass


def json_bytes(value: dict) -> bytes:
  return json.dumps(
      value, sort_keys=True, separators=(",", ":"), allow_nan=False
  ).encode("utf-8")


def make_row(
    payload: dict,
    sample: dict,
    identity: dict,
    received_ts: str,
    now: datetime,
) -> dict:
  """Build the DynamoDB row item and raw S3 metadata."""
  device = identity["device_id"]
  env = identity["env"]
  s_hash = compute_sample_hash(device, sample)

  raw = {
      "schema_version": 1,
      "env": env,
      "source": identity["source"],
      "run_id": identity["run_id"],
      "device_id": device,
      "sample": deepcopy(sample),
      "sample_hash": s_hash,
      "received_ts": received_ts,
      "first_publish_ts": payload["publish_ts"],
  }

  return {
      "pk": f"{env}#{device}",
      "seq": int(sample["seq"]),
      "sample_hash": s_hash,
      "created_epoch": int(now.timestamp()),
      "expires_at": int(now.timestamp()) + RETENTION_SECONDS,
      "raw_key": (
          f"raw/env={env}/source={identity['source']}/run_id={identity['run_id']}/"
          f"device_id={device}/seq={sample['seq']}.json"
      ),
      "raw_json": json_bytes(raw).decode("utf-8"),
      "complete": False,
  }


def persist(store: Any, candidate: dict, now: datetime) -> Tuple[dict, bool]:
  """Execute the 3-step dual-store persistence flow:

  1. Write intent to DynamoDB (complete = False).
  2. Put raw JSON object to S3.
  3. Mark complete = True in DynamoDB.
  """
  row = store.ensure_intent(candidate)
  if row["sample_hash"] != candidate["sample_hash"]:
    raise Conflict(
        f"Business key pk={candidate['pk']} seq={candidate['seq']} reused with"
        " different hash"
    )
  if int(now.timestamp()) >= row["expires_at"]:
    raise Conflict("Sample is outside deduplication retention window")

  # Ensure S3 raw data exists
  store.ensure_raw(row)
  first_completion = store.complete(
      row, now.isoformat().replace("+00:00", "Z")
  )
  return row, first_completion


class MemoryStore:
  """In-memory mock store for local testing without AWS."""

  def __init__(self):
    self.rows = {}
    self.objects = {}

  def ensure_intent(self, row: dict) -> dict:
    key = (row["pk"], row["seq"])
    if key not in self.rows:
      self.rows[key] = deepcopy(row)
    return deepcopy(self.rows[key])

  def ensure_raw(self, row: dict) -> None:
    value = row["raw_json"].encode("utf-8")
    existing = self.objects.setdefault(row["raw_key"], value)
    if existing != value:
      raise Conflict("S3 raw object payload differs from first intent")

  def complete(self, row: dict, timestamp: str) -> bool:
    existing = self.rows[(row["pk"], row["seq"])]
    if existing["complete"]:
      return False
    existing.update(complete=True, stored_ts=timestamp)
    return True


class AwsStore:
  """Production adapter communicating with AWS DynamoDB and S3."""

  def __init__(self, table, s3_client, bucket_name: str):
    self.table = table
    self.s3 = s3_client
    self.bucket = bucket_name

  def ensure_intent(self, row: dict) -> dict:
    try:
      self.table.put_item(
          Item=row,
          ConditionExpression=(
              "attribute_not_exists(pk) AND attribute_not_exists(seq)"
          ),
      )
      return row
    except ClientError as exc:
      if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
        raise
    existing = self.table.get_item(
        Key={"pk": row["pk"], "seq": row["seq"]}, ConsistentRead=True
    ).get("Item")
    if existing is None:
      raise RuntimeError(
          "Conditional intent disappeared unexpectedly; retry message"
      )
    return existing

  def ensure_raw(self, row: dict) -> None:
    value = row["raw_json"].encode("utf-8")
    try:
      self.s3.put_object(
          Bucket=self.bucket,
          Key=row["raw_key"],
          Body=value,
          ContentType="application/json",
          ServerSideEncryption="AES256",
          IfNoneMatch="*",
      )
    except ClientError as exc:
      if exc.response["Error"]["Code"] not in ("PreconditionFailed", "412"):
        raise
      # If already exists, verify content matches
      response = self.s3.get_object(Bucket=self.bucket, Key=row["raw_key"])
      with response["Body"] as stream:
        if stream.read() != value:
          raise Conflict("Existing S3 object differs from current sample")

  def complete(self, row: dict, timestamp: str) -> bool:
    try:
      self.table.update_item(
          Key={"pk": row["pk"], "seq": row["seq"]},
          UpdateExpression="SET complete = :yes, stored_ts = :ts",
          ConditionExpression="sample_hash = :h AND complete = :no",
          ExpressionAttributeValues={
              ":yes": True,
              ":no": False,
              ":h": row["sample_hash"],
              ":ts": timestamp,
          },
      )
      return True
    except ClientError as exc:
      if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
        raise
      return False