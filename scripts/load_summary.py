"""Summarise the accepted load runs in evidence/T4.4 into a table and a chart.

Usage: python scripts/load_summary.py evidence/T4.4 evidence/T4.6
Reads only the run folders (manifest.json, events.jsonl, reconcile.txt); no AWS calls.
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)


def pct(values, p):  # nearest-rank percentile
    v = sorted(values)
    return v[max(0, round(p / 100 * len(v)) - 1)]


rows = []
for run in sorted(src.glob("dev-cohort*-run*")):
    m = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    if m["status"] != "completed":
        continue  # failed run, reported in evidence/T4.4/run.md
    sent, rtt = {}, []
    for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        key = (e.get("device_id"), e.get("seq"))
        if e["event"] == "publish_attempt":
            sent[key] = e["elapsed_s"]
        elif e["event"] == "puback":
            rtt.append((e["elapsed_s"] - sent[key]) * 1000)
    found = (run / "reconcile.txt").read_text(encoding="utf-8-sig").splitlines()[-1].split()[0]  # "500/500"
    rows.append({
        "run": m["run_id"], "sources": len(m["device_ids"]), "found": found,
        "ramp_s": m["ramp_s"], "peak": m["peak_connections"],
        "conn_min": m["connection_minutes"], "cpu_s": m["process_cpu_s"],
        "p50": pct(rtt, 50), "p95": pct(rtt, 95), "max": max(rtt),
    })

lines = ["| Run | Sources | F/G | Ramp (s) | Peak conn | Conn-min | CPU (s) | PUBACK p50 / p95 / max (ms) |",
         "|---|---|---|---|---|---|---|---|"]
for r in rows:
    lines.append(f"| {r['run']} | {r['sources']} | {r['found']} | {r['ramp_s']:.1f} | {r['peak']} | "
                 f"{r['conn_min']:.1f} | {r['cpu_s']:.2f} | {r['p50']:.0f} / {r['p95']:.0f} / {r['max']:.0f} |")
for n in sorted({r["sources"] for r in rows}):
    g = [r for r in rows if r["sources"] == n]
    avg = lambda k: sum(r[k] for r in g) / len(g)
    lines.append(f"| **mean, {n} sources** | {n} | | {avg('ramp_s'):.1f} | | {avg('conn_min'):.1f} | "
                 f"{avg('cpu_s'):.2f} | {avg('p50'):.0f} / {avg('p95'):.0f} / {avg('max'):.0f} |")
(out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

names = [r["run"].replace("dev-", "") for r in rows]
x = list(range(len(rows)))
fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4))
a.bar([i - 0.2 for i in x], [r["p50"] for r in rows], 0.4, label="p50")
a.bar([i + 0.2 for i in x], [r["p95"] for r in rows], 0.4, label="p95")
a.set_title("PUBACK latency (ms)")
a.legend(loc="lower right")
b.bar(x, [r["cpu_s"] for r in rows])
b.set_title("Generator process CPU per run (s)")
for ax in (a, b):
    ax.set_xticks(x, names, rotation=30, ha="right")
fig.tight_layout()
fig.savefig(out / "load.png", dpi=120)
print("\n".join(lines))
