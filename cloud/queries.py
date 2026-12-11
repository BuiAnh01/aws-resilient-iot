from typing import Any, Dict, List, Optional, Tuple
from boto3.dynamodb.conditions import Key


def make_pk(env: str, device_id: str) -> str:
    return f"{env}#{device_id}"


class TelemetryQueries:
    def __init__(self, table_resource):
        self.table = table_resource

    def get_latest_samples(
        self,
        env: str,
        device_id: str,
        limit: int = 10,
        exclusive_start_key: Optional[Dict[str, Any]] = None,
    ) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        params = {
            "KeyConditionExpression": Key("pk").eq(make_pk(env, device_id)),
            "ScanIndexForward": False,
            "Limit": limit,
        }
        if exclusive_start_key:
            params["ExclusiveStartKey"] = exclusive_start_key

        response = self.table.query(**params)
        return response.get("Items", []), response.get("LastEvaluatedKey")

    def get_sample_range(
        self,
        env: str,
        device_id: str,
        start_seq: int,
        end_seq: int,
        limit: Optional[int] = None,
        exclusive_start_key: Optional[Dict[str, Any]] = None,
    ) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        if start_seq > end_seq:
            raise ValueError("start_seq cannot exceed end_seq")

        params = {
            "KeyConditionExpression": Key("pk").eq(make_pk(env, device_id)) & Key("seq").between(start_seq, end_seq),
            "ScanIndexForward": True,
        }
        if limit is not None:
            params["Limit"] = limit
        if exclusive_start_key:
            params["ExclusiveStartKey"] = exclusive_start_key

        response = self.table.query(**params)
        return response.get("Items", []), response.get("LastEvaluatedKey")

    def get_sample(
        self,
        env: str,
        device_id: str,
        seq: int,
        consistent_read: bool = False,
    ) -> Optional[Dict[str, Any]]:
        response = self.table.get_item(
            Key={"pk": make_pk(env, device_id), "seq": int(seq)},
            ConsistentRead=consistent_read,
        )
        return response.get("Item")