"""Record the ESP32 serial log and build test reports from it (tasks T1.5, T1.6, T1.9 in docs/tasks.md)."""
import argparse
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import re

from jsonschema import ValidationError

from cloud.canonical import compute_sample_hash
from cloud.validation import UINT64_MAX, VALIDATOR, strict_json_loads

PERIOD_S = 60
MARKERS = ("start", "end", "wifi_off", "wifi_on", "wifi_recovered",
           "down", "up", "cloud_drained")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
EVENT = re.compile(r"\b(A_BOOT|A_SAMPLE|A_STATE|A_SAMPLE_ERROR) ")


def utc_text(value):
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_time(value):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("Timestamp must be UTC and end in Z")
    return datetime.fromisoformat(value)


def jsonl(path):
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            yield strict_json_loads(line)
        except ValueError as error:
            raise ValueError(f"{path.name}:{number}: invalid JSON line") from error


def write_line(stream, record):
    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    stream.flush()


def capture(folder, port_name):
    import serial

    # Set DTR/RTS before opening the port, so opening it does not reset the ESP32.
    port = serial.Serial(baudrate=115200, timeout=0.5)
    port.port = port_name
    port.dtr = False
    port.rts = False
    folder.mkdir(parents=True, exist_ok=True)
    with port, (folder / "uart.jsonl").open("x", encoding="utf-8") as output:
        print("Capturing UART at 115200. Ctrl+C stops the capture.", flush=True)
        partial = b""
        try:
            while True:
                partial += port.read_until(size=4096)
                if partial.endswith(b"\n") or len(partial) >= 8192:
                    line = partial.decode("utf-8", errors="replace").rstrip("\r\n")
                    write_line(output, {"utc": utc_text(datetime.now(UTC)), "line": line})
                    print(line, flush=True)
                    partial = b""
        except KeyboardInterrupt:
            if partial:
                write_line(output, {"utc": utc_text(datetime.now(UTC)),
                                    "line": partial.decode("utf-8", errors="replace")})


def read_uart(path):
    events, errors = [], []
    last = None
    for row in jsonl(path):
        when = utc_time(row["utc"])
        if last is not None and when < last:
            errors.append((when, "Host UTC moved backwards during capture"))
        last = when
        line = ANSI.sub("", row["line"])
        match = EVENT.search(line)
        if match is None:
            continue
        try:
            if match[1] == "A_SAMPLE_ERROR":
                raise ValueError("Firmware could not encode source sample")
            event = strict_json_loads(line[match.end():])
            events.append((when, match[1], event))
        except ValueError as error:
            errors.append((when, str(error)))
    return events, errors, last


def one_marker(marks, name):
    times = [when for when, kind in marks if kind == name]
    if len(times) != 1:
        raise ValueError(f"Expected exactly one '{name}' marker")
    return times[0]


def seq_value(seq):
    if not isinstance(seq, str) or not re.fullmatch(r"0|[1-9][0-9]{0,19}", seq):
        raise ValueError("seq must be a decimal uint64 string")
    if int(seq) > UINT64_MAX:
        raise ValueError("seq exceeds uint64 range")
    return seq


def source_ledger(events, device, env):
    rows, errors = {}, []
    previous_seq = -1
    # Place samples by the laptop's receive time; sample_ts may be null before NTP.
    for when, kind, event in events:
        if kind != "A_SAMPLE":
            continue
        try:
            payload = event["payload"]
            VALIDATOR.validate(payload)
            if payload["device_id"] != device or payload["power_profile"] != "P0":
                raise ValueError("Source belongs to a different device or profile")
            if len(payload["samples"]) != 1 or payload["publish_ts"] is not None:
                raise ValueError("Expected one unpublished sample in source event")
            sample = payload["samples"][0]
            seq = seq_value(sample["seq"])
            measured_ms = event["measured_ms"]
            if type(measured_ms) is not int or measured_ms < 0:
                raise ValueError("Invalid device uptime")
            if int(seq) <= previous_seq:
                raise ValueError(f"Duplicate or decreasing source seq {seq}")
            previous_seq = int(seq)
            rows[seq] = {
                "env": env, "device_id": device, "boot_id": payload["boot_id"],
                "seq": seq, "observed_utc": utc_text(when), "sample": sample,
                "measured_ms": measured_ms,
                "sample_hash": compute_sample_hash(device, sample),
            }
        except (ValueError, KeyError, TypeError) as error:
            errors.append(f"{utc_text(when)}: {error}")
        except ValidationError:
            errors.append(f"{utc_text(when)}: invalid telemetry schema")
    return rows, errors


def cloud_rows(path, env, device, *, dynamodb):
    index = {}
    for row in jsonl(path):
        if row.get("env") != env or row.get("device_id") != device:
            raise ValueError(f"{path.name}: row belongs to a different env or device")
        seq = seq_value(row["seq"] if dynamodb else row["sample"]["seq"])
        digest = row["sample_hash"]
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"{path.name}: invalid hash for seq {seq}")
        if seq in index:
            raise ValueError(f"{path.name}: duplicate seq {seq}")
        if dynamodb and type(row.get("complete")) is not bool:
            raise ValueError(f"{path.name}: complete must be a JSON boolean")
        # Recompute the hash from the raw S3 content instead of trusting the stored hash.
        content_ok = dynamodb or compute_sample_hash(device, row["sample"]) == digest
        index[seq] = (digest, row["complete"] if dynamodb else content_ok)
    return index


def reconcile(source, ddb, s3, *, ready):
    expected = {seq: row["sample_hash"] for seq, row in source.items()}
    complete = sorted(
        (seq for seq, digest in expected.items()
         if ddb.get(seq) == (digest, True) and s3.get(seq) == (digest, True)), key=int
    )
    missing = sorted(set(expected) - set(complete), key=int)
    conflicts = sorted(
        (seq for seq, digest in expected.items()
         if (seq in ddb and ddb[seq][0] != digest) or
         (seq in s3 and s3[seq] != (digest, True))), key=int
    )
    unexpected = sorted((set(ddb) | set(s3)) - set(expected), key=int)
    sufficient = ready and bool(expected)
    return {
        "status": ("FAIL" if missing or unexpected or conflicts else "PASS")
        if sufficient else "INSUFFICIENT_EVIDENCE",
        "g_count": len(expected), "f_count": len(complete), "f_seq": complete,
        "missing_seq": missing, "conflicting_seq": conflicts, "unexpected_seq": unexpected,
        "loss_pct": 100 * len(missing) / len(expected) if sufficient else None,
    }


def window_coverage(ledger, start, end):
    # Count only whole 60 s slots; report the leftover tail separately.
    count = int((end - start).total_seconds() // PERIOD_S)
    observed = {int((utc_time(row["observed_utc"]) - start).total_seconds() // PERIOD_S)
                for row in ledger.values()}
    covered = sum(slot in observed for slot in range(count))
    return {
        "period_s": PERIOD_S, "full_slots": count, "observed_slots": covered,
        "unobserved_slots": [slot + 1 for slot in range(count) if slot not in observed],
        "tail_s": (end - start).total_seconds() - count * PERIOD_S,
        "coverage_pct": 100 * covered / count if count else None,
    }


def outage_window(marks, start, end):
    off = one_marker(marks, "wifi_off")
    on = one_marker(marks, "wifi_on")
    recovery = [when for when, kind in marks if kind == "wifi_recovered"]
    if len(recovery) > 1 or not start <= off < on <= end or (
        recovery and not on <= recovery[0] <= end
    ):
        raise ValueError("Expected start <= wifi_off < wifi_on <= wifi_recovered <= end")
    return off, on, recovery[0] if recovery else None


def downtime(marks, start, end, outage):
    intervals = []
    if outage:
        off, _, recovered = outage
        intervals.append((off, recovered or end))
    down = None
    for when, kind in marks:
        if kind not in {"down", "up"}:
            continue
        if not start <= when <= end or (kind == "down") == (down is not None):
            raise ValueError("Down/up markers must alternate within the window")
        if kind == "down":
            down = when
        else:
            intervals.append((down, when))
            down = None
    if down is not None:
        # An outage still open at the end counts only up to the end.
        intervals.append((down, end))
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return [{"start_utc": utc_text(a), "end_utc": utc_text(b),
             "duration_s": (b - a).total_seconds()} for a, b in merged]


def report(folder, *, source_complete=False):
    meta = strict_json_loads((folder / "run.json").read_text(encoding="utf-8-sig"))
    task = meta["task"]
    if task not in {"T1.5", "T1.6"}:
        raise ValueError("run.json task must be T1.5 or T1.6")
    for field in ("run_id", "env", "device_id", "firmware_revision", "config_label"):
        if not isinstance(meta.get(field), str) or not meta[field].strip():
            raise ValueError(f"run.json requires {field}")
    marks = [(utc_time(row["utc"]), row["marker"]) for row in jsonl(folder / "markers.jsonl")]
    if any(kind not in MARKERS for _, kind in marks):
        raise ValueError("Unknown marker in markers.jsonl")
    if marks != sorted(marks, key=lambda entry: entry[0]):
        raise ValueError("Markers are out of UTC order")
    start, end = (one_marker(marks, key) for key in ("start", "end"))
    if end <= start:
        raise ValueError("end must be after start")
    events, parse_errors, capture_end = read_uart(folder / "uart.jsonl")
    window = [(when, kind, event) for when, kind, event in events if start <= when < end]
    source, errors = source_ledger(window, meta["device_id"], meta["env"])
    errors += [f"{utc_text(when)}: {reason}" for when, reason in parse_errors if start <= when < end]
    coverage = window_coverage(source, start, end)
    # A boot before start still belongs to the window if the device kept running.
    boots = [e for when, kind, e in events if kind == "A_BOOT" and when < end]
    boots_by_id = {boot["boot_id"]: boot for boot in boots}
    used_ids = {row["boot_id"] for row in source.values()}
    used_boots = [boots_by_id[key] for key in sorted(used_ids & boots_by_id.keys())]
    boot_identity_ok = (
        bool(re.fullmatch(r"[0-9a-f]{64}", meta.get("elf_sha256") or "")) and
        bool(used_ids) and used_ids <= boots_by_id.keys() and
        all(boot["device_id"] == meta["device_id"] and boot["elf_sha256"] == meta.get("elf_sha256")
            and boot["network_enabled"] is True for boot in used_boots)
    )
    # Match each sample with its end-of-cycle line, even if that flush ended after end.
    states = [(when, e) for when, kind, e in events if kind == "A_STATE"]
    seen_states = {(e["boot_id"], e["seq"]) for _, e in states}
    missing_state = [seq for seq, row in source.items() if (row["boot_id"], seq) not in seen_states]
    orphan_state = [e["seq"] for when, e in states if start + timedelta(seconds=30) <= when < end
                    and e["seq"] not in source]
    known_capture = (bool(events) and events[0][0] <= start and capture_end is not None and
                     capture_end >= end and not errors and not missing_state and not orphan_state)
    ledger_ready = (source_complete and known_capture and bool(source) and
                    not coverage["unobserved_slots"])
    drain_marks = [when for when, kind in marks if kind == "cloud_drained"]
    cloud_drained = len(drain_marks) == 1 and drain_marks[0] >= end
    ddb_path, s3_path = folder / "dynamodb.jsonl", folder / "s3.jsonl"
    ddb = cloud_rows(ddb_path, meta["env"], meta["device_id"], dynamodb=True) if ddb_path.exists() else {}
    s3 = cloud_rows(s3_path, meta["env"], meta["device_id"], dynamodb=False) if s3_path.exists() else {}
    match = reconcile(source, ddb, s3, ready=ledger_ready and boot_identity_ok and cloud_drained and
                      ddb_path.exists() and s3_path.exists())
    outage = outage_window(marks, start, end) if task == "T1.5" else None
    intervals = downtime(marks, start, end, outage)

    checks = {"capture_complete": known_capture, "boot_identity_matches": boot_identity_ok}
    details = {}
    if outage:
        off, on, recovered = outage
        before = [e for when, e in states if off - timedelta(seconds=80) <= when < off]
        after = [e for when, e in states if recovered is not None and recovered <= when < end]
        latest_before_sample = next((e["payload"]["samples"][0]["seq"]
                                     for when, k, e in reversed(events)
                                     if k == "A_SAMPLE" and when < off
                                     and "payload" in e and e["payload"].get("samples")), None)
        offline_failures = sum(not e["ok"] for when, e in states if off <= when < on)
        off_seconds = (on - off).total_seconds()
        checks.update({
            "prerequisites_confirmed": meta.get("prerequisites_confirmed") is True,
            "single_boot": len(used_ids | {e["boot_id"] for _, k, e in window if k == "A_BOOT"}) == 1,
            "start_queue_empty": bool(before) and before[-1]["queue"] == before[-1]["pending"] == 0
            and before[-1]["boot_id"] in used_ids and before[-1]["seq"] == latest_before_sample,
            "wifi_off_at_least_600s": off_seconds >= 600,
            "offline_flush_observed": offline_failures > 0,
            "recovery_observed": recovered is not None,
            "end_queue_drained": bool(after) and after[-1]["queue"] == after[-1]["pending"] == 0
            and after[-1]["boot_id"] in used_ids,
            "drop_counter_unchanged": bool(before and after) and before[-1]["dropped"] == after[-1]["dropped"],
        })
        details = {"wifi_off_utc": utc_text(off), "wifi_on_utc": utc_text(on),
                   "wifi_recovered_utc": utc_text(recovered) if recovered else None, "wifi_off_s": off_seconds,
                   "offline_failed_attempts": offline_failures}
        if not (ledger_ready and boot_identity_ok and checks["prerequisites_confirmed"]) or match["status"] == "INSUFFICIENT_EVIDENCE":
            status = "INSUFFICIENT_EVIDENCE"
        else:
            status = "PASS" if all(checks.values()) and match["status"] == "PASS" else "FAIL"
    else:
        checks["candidate_recorded"] = bool(meta.get("candidate_ref"))
        checks["has_full_measured_slot"] = coverage["observed_slots"] > 0
        checks["no_intentional_wifi_cut"] = not any(kind.startswith("wifi_") for _, kind in marks)
        # Partial coverage is still reported; loss is computed only with complete G and F.
        status = "READY_FOR_REVIEW" if all(checks.values()) else "INSUFFICIENT_EVIDENCE"
    return source, {
        "run_id": meta["run_id"], "task": task, "env": meta["env"], "device_id": meta["device_id"],
        "firmware_revision": meta["firmware_revision"], "config_label": meta["config_label"],
        "candidate_ref": meta.get("candidate_ref"), "elf_sha256": meta.get("elf_sha256"),
        "start_utc": utc_text(start), "end_utc": utc_text(end),
        "duration_s": (end - start).total_seconds(), "boot_ids": sorted(used_ids),
        "recorded_downtime_s": sum(row["duration_s"] for row in intervals),
        "downtime_intervals": intervals, "coverage": coverage, "outage": details,
        "failed_flush_utc": [utc_text(when) for when, event in states
                             if start <= when < end and not event["ok"]],
        "source_complete_confirmed": source_complete, "cloud_drained": cloud_drained,
        "checks": checks, "parse_errors": errors, "missing_state_seq": missing_state,
        "state_without_sample_seq": orphan_state, "reconciliation": match, "status": status,
        "inputs": ["run.json", "uart.jsonl", "markers.jsonl"] +
        [p.name for p in (ddb_path, s3_path) if p.exists()],
    }


def p0_report(path, *, boot_id=None, cadence_tolerance_ms=1000):
    events, parse_errors, _ = read_uart(path)
    boots = {event["boot_id"]: (when, event) for when, kind, event in events
             if kind == "A_BOOT"}
    if not boots or (boot_id is not None and boot_id not in boots):
        raise ValueError("Capture A_BOOT for the requested boot before collecting samples")
    boot_id = boot_id or next(reversed(boots))
    boot_time, boot = boots[boot_id]
    next_boot = min((time for time, _ in boots.values() if time > boot_time), default=None)
    session = [(when, kind, event) for when, kind, event in events
               if when >= boot_time and (next_boot is None or when < next_boot)]
    sample_events = [item for item in session if item[1] == "A_SAMPLE"]
    source, errors = source_ledger(sample_events, boot["device_id"], None)
    rows = list(source.values())
    states = [event for _, kind, event in session if kind == "A_STATE"]
    state_index = {event["seq"]: event for event in states if event["boot_id"] == boot_id}
    # measured_ms is ESP32 uptime, so the 60 s cycle can be checked even before NTP.
    first_100 = rows[:100]
    gaps = [b["measured_ms"] - a["measured_ms"] for a, b in zip(first_100, first_100[1:])]
    bad_gaps = [i + 2 for i, gap in enumerate(gaps)
                if abs(gap - PERIOD_S * 1000) > cadence_tolerance_ms]
    state_seq = {row["seq"] for row in first_100}
    missing_state = sorted(state_seq - state_index.keys(), key=int)
    failed_state = sorted((seq for seq in state_seq & state_index.keys()
                           if state_index[seq]["ok"] is not True), key=int)
    observed_drops = max((int(event["dropped"]) for event in state_index.values()), default=0)
    overflow_seq = [
        after["seq"] for before, after in zip(states, states[1:])
        if before["boot_id"] == after["boot_id"] == boot_id
        and before["queue"] == after["queue"] == 20 and before["ok"] is after["ok"] is False
        and int(after["seq"]) == int(before["seq"]) + 1
        and int(after["dropped"]) == int(before["dropped"]) + 1
    ]
    errors += [reason for when, reason in parse_errors
               if when >= boot_time and (next_boot is None or when < next_boot)]
    if any(row["boot_id"] != boot_id for row in rows):
        errors.append("Sample boot ID differs from A_BOOT")
    if len(state_index) != len(states):
        errors.append("Duplicate or mismatched A_STATE in the selected boot")
    if cadence_tolerance_ms < 0 or cadence_tolerance_ms >= PERIOD_S * 1000:
        raise ValueError("Choose a cadence tolerance from 0 to 59999 ms")
    complete = len(first_100) == 100 and not (errors or missing_state)
    # This checks the 100-cycle run only; reboot and seq limits are tested separately.
    if not complete or boot["network_enabled"] is not True:
        status = "INSUFFICIENT_EVIDENCE"
    elif bad_gaps or failed_state or any(int(state_index[seq]["dropped"]) for seq in state_seq):
        status = "FAIL"
    else:
        status = "READY_FOR_REVIEW"
    return {
        "status": status, "device_id": boot["device_id"], "boot_id": boot_id,
        "elf_sha256": boot["elf_sha256"], "network_enabled": boot["network_enabled"],
        "captured_samples": len(rows), "required_samples": 100, "cadence_ms": PERIOD_S * 1000,
        "cadence_tolerance_ms": cadence_tolerance_ms, "checked_gaps": len(gaps),
        "min_gap_ms": min(gaps, default=None), "max_gap_ms": max(gaps, default=None),
        "bad_gap_cycles": bad_gaps,
        "first_sample": first_100[0] if first_100 else None,
        "last_checked_sample": first_100[-1] if first_100 else None,
        "read_errors_in_first_100": sum(row["sample"]["status"] == "READ_ERROR" for row in first_100),
        "missing_state_seq": missing_state, "failed_delivery_seq": failed_state,
        "max_drop_counter": observed_drops, "overflow_observed_seq": overflow_seq,
        "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture_cmd = commands.add_parser("capture")
    capture_cmd.add_argument("folder", type=Path)
    capture_cmd.add_argument("--port", required=True)
    mark_cmd = commands.add_parser("mark")
    mark_cmd.add_argument("folder", type=Path)
    mark_cmd.add_argument("marker", choices=MARKERS)
    report_cmd = commands.add_parser("report")
    report_cmd.add_argument("folder", type=Path)
    report_cmd.add_argument("--source-complete", action="store_true",
                            help="Confirm UART captured the whole window and its sample boundaries")
    p0_cmd = commands.add_parser("p0", help="Check a 100-cycle serial capture")
    p0_cmd.add_argument("folder", type=Path)
    p0_cmd.add_argument("--boot-id")
    p0_cmd.add_argument("--cadence-tolerance-ms", type=int, default=1000)
    args = parser.parse_args()
    try:
        if args.command == "capture":
            capture(args.folder, args.port)
        elif args.command == "mark":
            args.folder.mkdir(parents=True, exist_ok=True)
            marker = {"utc": utc_text(datetime.now(UTC)), "marker": args.marker}
            with (args.folder / "markers.jsonl").open("a", encoding="utf-8") as stream:
                write_line(stream, marker)
            print(f"{marker['utc']} {marker['marker']}")
        elif args.command == "p0":
            result = p0_report(args.folder / "uart.jsonl", boot_id=args.boot_id,
                               cadence_tolerance_ms=args.cadence_tolerance_ms)
            output = args.folder / "p0-report.json"
            output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(f"100-cycle check: {result['status']} ({result['captured_samples']} samples) -> {output}")
        else:
            source, manifest = report(args.folder, source_complete=args.source_complete)
            with (args.folder / "source.jsonl").open("w", encoding="utf-8") as stream:
                for row in source.values():
                    write_line(stream, row)
            output = args.folder / "manifest.json"
            output.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"{manifest['task']} {manifest['status']} -> {output}")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Evidence error: {error}\n")


if __name__ == "__main__":
    main()
