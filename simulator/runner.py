import argparse
import json
import os
import random
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cloud.canonical import compute_sample_hash
from cloud.validation import VALIDATOR
from simulator.checkpoint import Checkpoint
from simulator.identities import Identity, inventory, load_identities, load_json, plan_inventory
from simulator.limits import SLOT_COUNT, SLOT_SECONDS, Limits, verify_live_gate
from simulator.mqtt import MqttConnection


def utc_text(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")


class Clock:
    def __init__(self, offline: bool):
        self.offline = offline
        self.elapsed = 0.0
        self.started = datetime.now(UTC)

    def now(self) -> float:
        return self.elapsed if self.offline else time.monotonic()

    def utc(self) -> datetime:
        return self.started + timedelta(seconds=self.elapsed) if self.offline else datetime.now(UTC)

    def sleep_until(self, deadline: float) -> None:
        remaining = max(0.0, deadline - self.now())
        if self.offline:
            self.elapsed += remaining
        elif remaining:
            time.sleep(remaining)


class Evidence:
    def __init__(self, directory: Path, clock: Clock):
        self.directory = directory
        self.clock = clock
        self.started = clock.now()
        self.lock = threading.Lock()

    def append(self, name: str, record: dict) -> None:
        with self.lock, (self.directory / f"{name}.jsonl").open("a", encoding="utf-8") as file:
            row = {"utc": utc_text(self.clock.utc()), "elapsed_s": round(self.clock.now() - self.started, 3)}
            file.write(json.dumps(row | record, separators=(",", ":")) + "\n")
            if name == "generated":
                # The ledger must hold the sample before publish, even if the ACK is lost.
                file.flush()
                os.fsync(file.fileno())

    def event(self, event: str, **details) -> None:
        self.append("events", {"event": event, **details})


class ConnectionMeter:
    def __init__(self, clock: Clock):
        self.clock = clock
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0
        self.seconds = 0.0
        self.last_change = clock.now()

    def change(self, delta: int) -> None:
        with self.lock:
            now = self.clock.now()
            self.seconds += self.active * (now - self.last_change)
            self.last_change = now
            self.active += delta
            self.peak = max(self.peak, self.active)


class OfflineConnection:
    def __init__(self, on_change):
        self.on_change = on_change
        self.connected = False

    def connect(self, deadline):
        self.connected = True
        self.on_change(1)
        return "connack"

    def is_connected(self):
        return self.connected

    def publish(self, topic, payload, deadline):
        return "puback"

    def close(self):
        if self.connected:
            self.connected = False
            self.on_change(-1)


@dataclass
class Source:
    identity: Identity
    connection: MqttConnection | OfflineConnection | None = None
    last_connect: float = float("-inf")

    @property
    def device_id(self) -> str:
        return self.identity.device_id

    def connected(self) -> bool:
        return self.connection is not None and self.connection.is_connected()

    def close(self) -> None:
        if self.connection is not None:
            self.connection.close()
            self.connection = None


class Pace:
    def __init__(self, clock: Clock, rate: int):
        self.clock = clock
        self.interval = 1 / rate
        self.next_at = clock.now()
        self.lock = threading.Lock()

    def take(self, deadline: float) -> bool:
        with self.lock:
            if max(self.next_at, self.clock.now()) >= deadline:
                return False
            self.clock.sleep_until(self.next_at)
            now = self.clock.now()
            self.next_at = now + self.interval
            return now < deadline


class Runner:
    def __init__(
        self, identities, limits, checkpoint, namespace, output, seed,
        synced_clock, endpoint=None, connection_factory=None,
    ):
        self.limits = limits
        self.checkpoint = checkpoint
        self.namespace = namespace
        self.sources = [Source(identity) for identity in identities]
        self.clock = Clock(offline=endpoint is None)
        self.evidence = Evidence(output, self.clock)
        self.seed = seed
        self.synced_clock = synced_clock
        self.boot_id = f"sim-{uuid.uuid4().hex}"
        self.meter = ConnectionMeter(self.clock)
        self.connect_pace = Pace(self.clock, limits.connect_per_sec)
        self.publish_pace = Pace(self.clock, limits.publish_per_sec)
        self.pool = None
        if connection_factory is not None:
            self.make_connection = connection_factory
        elif endpoint is None:
            self.make_connection = lambda identity: OfflineConnection(self.meter.change)
        else:
            self.make_connection = lambda identity: MqttConnection(identity, endpoint, self.meter.change)

    def close_connection(self, source: Source, **details) -> None:
        if source.connection is not None:
            source.close()
            self.evidence.event("connection_closed", device_id=source.device_id, **details)

    def connect(self, source: Source, deadline: float) -> str:
        self.close_connection(source)
        # AWS IoT allows one CONNECT per second per client ID.
        earliest = source.last_connect + 1.05
        if earliest >= deadline:
            return "connect_window_missed"
        self.clock.sleep_until(earliest)
        if not self.connect_pace.take(deadline):
            return "connect_window_missed"
        source.last_connect = self.clock.now()
        source.connection = self.make_connection(source.identity)
        self.evidence.event("connect_attempt", device_id=source.device_id)
        result = source.connection.connect(min(deadline, self.clock.now() + self.limits.connect_timeout))
        if result == "connack" and self.clock.now() >= deadline:
            result = "late_connack"
        self.evidence.event(result, device_id=source.device_id)
        if result != "connack":
            self.close_connection(source)
        return result

    def publish(self, source: Source, slot: int, deadline: float) -> str:
        try:
            if self.clock.now() >= deadline:
                return "send_window_missed"
            seq = self.checkpoint.reserve(self.namespace, source.device_id, source.identity.first_seq)
            stamp = utc_text(self.clock.utc()) if self.synced_clock else None
            values = random.Random(f"{self.seed}:{source.device_id}:{slot}")
            sample = {
                "seq": seq,
                "sample_ts": stamp,
                "clock_quality": "SYNCED" if self.synced_clock else "UNSYNCED",
                "status": "OK",
                "temperature_c": values.randint(22000, 32000) / 1000,
                "humidity_pct": values.randint(45000, 75000) / 1000,
            }
            payload = {
                "schema_version": 1, "device_id": source.device_id, "boot_id": self.boot_id,
                "publish_ts": stamp, "power_profile": "simulated", "samples": [sample],
            }
            VALIDATOR.validate(payload)
            wire = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            if len(wire) >= 2048:
                raise ValueError("Payload is over the telemetry contract size")
            self.evidence.append("generated", {
                "env": "dev", "device_id": source.device_id, "seq": seq, "slot": slot,
                "sample_hash": compute_sample_hash(source.device_id, sample),
                "topic": source.identity.topic, "payload_bytes": len(wire), "payload": payload,
            })

            if not source.connected():
                result = "not_connected"
            elif not self.publish_pace.take(deadline):
                result = "send_window_missed_after_generation"
            elif not source.connected():
                result = "disconnected_after_generation"
            else:
                self.evidence.event("publish_attempt", device_id=source.device_id, seq=seq, slot=slot)
                now = self.clock.now()
                result = source.connection.publish(
                    source.identity.topic, wire, min(deadline, now + self.limits.puback_timeout)
                ) if now < deadline else "send_window_missed_after_generation"
                if result == "puback" and self.clock.now() >= deadline:
                    result = "late_puback"
            self.evidence.event(result, device_id=source.device_id, seq=seq, slot=slot)
            return result
        finally:
            self.close_connection(source, slot=slot)

    def _map(self, operation):
        if self.pool is None:
            return [operation(source) for source in self.sources]
        return list(self.pool.map(operation, self.sources))

    def _schedule(self, manifest: dict) -> str:
        ramp_start = self.clock.now()
        ramp_end = ramp_start + self.limits.ramp_seconds
        initial = self._map(lambda source: self.connect(source, ramp_end))
        # Count only devices still connected when the window starts.
        connected = sum(source.connected() for source in self.sources)
        manifest.update(
            ramp_s=round(self.clock.now() - ramp_start, 3),
            initial_connacks=initial.count("connack"),
            initial_connected=connected,
        )
        if connected != len(self.sources) or self.clock.now() >= ramp_end:
            return "ramp_incomplete"

        start = self.clock.now()
        manifest["window_start_utc"] = utc_text(self.clock.utc())
        for index in range(SLOT_COUNT):
            slot = index + 1
            slot_start = start + index * SLOT_SECONDS
            slot_end = slot_start + SLOT_SECONDS
            self.clock.sleep_until(slot_start)
            # Keep the rest of the slot for reconnecting.
            cutoff = slot_end
            if slot < SLOT_COUNT:
                cutoff -= self.limits.connect_budget(len(self.sources))
            results = self._map(lambda source: self.publish(source, slot, cutoff))
            counts = {result: results.count(result) for result in sorted(set(results))}
            for source, result in zip(self.sources, results):
                if result == "send_window_missed":
                    self.evidence.event(result, device_id=source.device_id, slot=slot)
            manifest["slots"].append({"slot": slot, "results": counts})
            if slot < SLOT_COUNT:
                self._map(lambda source: self.connect(source, slot_end))

        self.clock.sleep_until(start + SLOT_COUNT * SLOT_SECONDS)
        manifest["window_end_utc"] = utc_text(self.clock.utc())
        complete = all(slot["results"] == {"puback": len(self.sources)} for slot in manifest["slots"])
        return "completed" if complete else "slots_incomplete"

    def run(self) -> dict:
        manifest = {
            "run_id": self.evidence.directory.name, "mode": "offline" if self.clock.offline else "aws_dev",
            "device_ids": [source.device_id for source in self.sources],
            "seed": self.seed, "boot_id": self.boot_id, "limits": asdict(self.limits),
            "started_utc": utc_text(self.clock.started),
            "synced_clock": self.synced_clock, "slots": [], "status": "aborted",
        }
        write_json(self.evidence.directory / "manifest.start.json", manifest)
        cpu_start = time.process_time()
        try:
            if self.clock.offline:
                manifest["status"] = self._schedule(manifest)
            else:
                with ThreadPoolExecutor(max_workers=self.limits.parallel) as self.pool:
                    manifest["status"] = self._schedule(manifest)
        finally:
            for source in self.sources:
                self.close_connection(source)
            manifest["peak_connections"] = self.meter.peak
            manifest["connection_minutes"] = round(self.meter.seconds / 60, 4)
            manifest["process_cpu_s"] = round(time.process_time() - cpu_start, 4)
            manifest["ended_utc"] = utc_text(self.clock.utc())
            write_json(self.evidence.directory / "manifest.json", manifest)
        return manifest


def cli() -> int:
    parser = argparse.ArgumentParser(description="CO3141 virtual telemetry load runner")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="Generate a dev inventory draft")
    plan.add_argument("cohort")
    plan.add_argument("--count", type=int, choices=[1, 10, 100], required=True)
    plan.add_argument("--output", type=Path, required=True)
    run = commands.add_parser("run", help="Run one offline or gated AWS dev workload")
    run.add_argument("--inventory", type=Path, required=True)
    run.add_argument("--config", type=Path, default=Path("simulator/config.example.json"))
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--checkpoint", type=Path)
    run.add_argument("--seed", type=int, required=True)
    run.add_argument("--synced-clock", action="store_true")
    run.add_argument("--live", action="store_true")
    run.add_argument("--approved-inventory", type=Path)
    run.add_argument("--private-dir", type=Path)
    run.add_argument("--init-checkpoint", action="store_true")
    args = parser.parse_args()

    if args.command == "plan":
        draft = plan_inventory(args.cohort, args.count)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        write_json(args.output, draft)
        print(f"Draft inventory: {args.output} ({args.count} identities)")
        return 0

    cohort = inventory(args.inventory)
    if len(cohort) not in {1, 10, 100} or any(
        entry["source"] != "simulated" or not device_id.startswith("sim-")
        for device_id, entry in cohort.items()
    ):
        raise ValueError("Select 1, 10 or 100 simulated dev identities")
    document = load_json(args.config)
    limits = Limits.from_document(document, len(cohort))
    endpoint = None
    namespace = "offline:dev"
    checkpoint_path = args.checkpoint or Path(".local/simulator/offline.sqlite3")
    if args.live:
        account, region, endpoint = verify_live_gate(document, limits)
        if not (args.approved_inventory and args.private_dir and args.checkpoint):
            raise ValueError("Live requires approved inventory, private directory and explicit checkpoint")
        if args.init_checkpoint and checkpoint_path.exists():
            raise ValueError("Checkpoint already exists; omit --init-checkpoint to reuse it")
        if not checkpoint_path.is_file() and not args.init_checkpoint:
            raise ValueError("Missing live checkpoint; initialize only with verified starting sequences")
        identities = load_identities(cohort, inventory(args.approved_inventory), args.private_dir, account, region)
        namespace = f"aws:{account}:{region}:dev"
    else:
        identities = [Identity(device_id) for device_id in cohort]

    args.output.mkdir(parents=True, exist_ok=False)
    for name in ("generated.jsonl", "events.jsonl"):
        (args.output / name).touch(exist_ok=False)
    write_json(args.output / "inventory.json", {"schema_version": 1, "devices": list(cohort.values())})
    runner = Runner(
        identities, limits, Checkpoint(checkpoint_path), namespace,
        args.output, args.seed, args.synced_clock, endpoint,
    )
    report = runner.run()
    print(f"{report['mode']}: {report['status']} ({report['initial_connected']}/{len(cohort)} ready)")
    print(f"Manifest: {args.output / 'manifest.json'}")
    return 0 if report["status"] == "completed" else 2


if __name__ == "__main__":
    try:
        sys.exit(cli())
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Simulator: {exc}", file=sys.stderr)
        sys.exit(2)
