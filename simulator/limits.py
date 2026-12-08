import math
import re
from dataclasses import dataclass, fields

from simulator.identities import ACCOUNT_ID

SLOT_SECONDS = 60
SLOT_COUNT = 5


@dataclass(frozen=True)
class Limits:
    connect_per_sec: int
    publish_per_sec: int
    parallel: int
    max_clients: int
    ramp_seconds: int
    connect_timeout: int
    puback_timeout: int

    @classmethod
    def from_document(cls, document: dict, count: int):
        settings = document.get("limits")
        names = {field.name for field in fields(cls)}
        if not isinstance(settings, dict) or settings.keys() != names:
            raise ValueError("Provide exactly the fields in the example limits block")
        if any(type(value) is not int or value <= 0 for value in settings.values()):
            raise ValueError("Limits must be positive integers")
        limits = cls(**settings)
        if not (count <= limits.max_clients <= 100 and limits.parallel <= limits.max_clients):
            raise ValueError("Configured concurrency cannot accommodate the selected cohort")
        if limits.ramp_seconds > 300:
            raise ValueError("Ramp must be at most 300 seconds")
        if limits.connect_budget(count) > limits.ramp_seconds:
            raise ValueError("Ramp is too short for the configured connect pace and timeout")
        if limits.connect_budget(count) + limits.publish_budget(count) >= SLOT_SECONDS:
            raise ValueError("Publish and reconnect budgets must fit within one 60-second slot")
        return limits

    def connect_budget(self, count: int) -> int:
        return math.ceil(count / self.connect_per_sec) + math.ceil(count / self.parallel) * self.connect_timeout

    def publish_budget(self, count: int) -> int:
        return math.ceil(count / self.publish_per_sec) + math.ceil(count / self.parallel) * self.puback_timeout


def verify_live_gate(document: dict, limits: Limits) -> tuple[str, str, str]:
    gate = document.get("aws_dev")
    if not isinstance(gate, dict) or gate.get("approved") is not True:
        raise ValueError("T4.2 live gate is pending account and pipeline verification")
    account, region, endpoint = (gate.get(key, "") for key in ("account_id", "region", "endpoint"))
    if not isinstance(account, str) or not ACCOUNT_ID.fullmatch(account):
        raise ValueError("Expected a 12-digit AWS dev account ID")
    if not isinstance(region, str) or not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]", region):
        raise ValueError("Invalid AWS dev region")
    if not isinstance(endpoint, str) or not re.fullmatch(
        rf"[a-z0-9]+-ats\.iot\.{re.escape(region)}\.amazonaws\.com", endpoint
    ):
        raise ValueError("Expected the dev ATS MQTT hostname for the approved region")
    for field in ("quota_evidence", "generator_evidence", "budget_evidence", "pipeline_evidence"):
        reference = gate.get(field)
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError(f"Live gate needs {field}")

    # Headroom đã được trừ khỏi quota của account và năng lực downstream.
    for field, requested in {
        "connect_per_sec": limits.connect_per_sec,
        "publish_per_sec": limits.publish_per_sec,
        "max_clients": limits.max_clients,
    }.items():
        headroom = gate.get(f"available_{field}")
        if type(headroom) is not int or not 0 < requested <= headroom:
            raise ValueError(f"Live limit exceeds verified headroom for {field}")
    return account, region, endpoint
