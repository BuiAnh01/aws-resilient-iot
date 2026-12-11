"""Read-only local text viewer for the latest completed telemetry samples (FR-07)."""

import argparse
from datetime import UTC, datetime
import json
import time
from typing import Any

from boto3.dynamodb.conditions import Key

from cloud.queries import make_pk


def utc_now_iso() -> str:
  return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def fetch_latest_completed(
    table: Any, env: str, device_id: str, limit: int = 10
) -> list[dict[str, Any]]:
  """Fetch up to `limit` latest dual-store completed samples with ConsistentRead."""
  if not 1 <= limit <= 10:
    raise ValueError("display limit must be between 1 and 10")

  kwargs: dict[str, Any] = {
      "KeyConditionExpression": Key("pk").eq(make_pk(env, device_id)),
      "ScanIndexForward": False,
      "ConsistentRead": True,
      "Limit": limit,
  }
  rows: list[dict[str, Any]] = []
  while True:
    response = table.query(**kwargs)
    for item in response.get("Items", []):
      if not item.get("complete"):
        continue
      raw = json.loads(item["raw_json"])
      rows.append({**raw, "stored_ts": item.get("stored_ts", "UNKNOWN")})
      if len(rows) == limit:
        return rows
    last_key = response.get("LastEvaluatedKey")
    if not last_key:
      return rows
    kwargs["ExclusiveStartKey"] = last_key


def _fmt_number(value: Any) -> str:
  return "-" if value is None else str(value)


def render_table(
    rows: list[dict[str, Any]], *, displayed_utc: str | None = None
) -> str:
  """Render up to 10 completed samples as an aligned UTC text table."""
  displayed = displayed_utc or utc_now_iso()
  headers = (
      "seq",
      "status",
      "temp_c",
      "hum_pct",
      "measured_utc",
      "received_utc",
      "stored_utc",
      "displayed_utc",
  )
  table_rows = [headers]
  for row in rows[:10]:
    sample = row["sample"]
    table_rows.append((
        str(sample["seq"]),
        sample["status"],
        _fmt_number(sample.get("temperature_c")),
        _fmt_number(sample.get("humidity_pct")),
        sample.get("sample_ts") or "UNSYNCED",
        row.get("received_ts") or "UNKNOWN",
        row.get("stored_ts") or "UNKNOWN",
        displayed,
    ))

  widths = [
      max(len(record[col]) for record in table_rows)
      for col in range(len(headers))
  ]
  lines = [
      " | ".join(record[col].ljust(widths[col]) for col in range(len(headers)))
      for record in table_rows
  ]
  separator = "-+-".join("-" * width for width in widths)
  lines.insert(1, separator)
  if len(table_rows) == 1:
    lines.append("(no completed samples found yet)")
  return "\n".join(lines)


def main() -> None:
  import boto3

  parser = argparse.ArgumentParser(
      description="Read-only DynamoDB local text viewer (10 latest samples, 10s refresh)"
  )
  parser.add_argument("--table", required=True, help="DynamoDB table name")
  parser.add_argument("--device", required=True, help="Device ID (e.g. esp32-01)")
  parser.add_argument("--env", choices=("dev", "prod"), default="dev")
  parser.add_argument("--region", default="ap-southeast-2")
  parser.add_argument("--limit", type=int, default=10)
  parser.add_argument("--interval", type=int, default=10)
  parser.add_argument("--once", action="store_true")
  args = parser.parse_args()

  if args.interval < 1:
    raise SystemExit("--interval must be at least 1 second")

  table = boto3.resource("dynamodb", region_name=args.region).Table(args.table)
  try:
    while True:
      now_str = utc_now_iso()
      rows = fetch_latest_completed(
          table, args.env, args.device, limit=args.limit
      )
      print(
          f"\n[{now_str}] env={args.env} device={args.device} table={args.table}"
      )
      print(render_table(rows, displayed_utc=now_str))
      if args.once:
        break
      time.sleep(args.interval)
  except KeyboardInterrupt:
    pass


if __name__ == "__main__":
  main()
