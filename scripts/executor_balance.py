#!/usr/bin/env python3
"""Report queue pressure and open runner slots for the two execution pools and plan a rebalance.

Counts pending (queued, pending, waiting, requested) and running runs in both repositories,
derives open slots from a configured concurrent-job limit (GitHub exposes no free-slot figure),
and computes how many movable pending runs would equalise pending-per-slot between the pools.

This script only reports. It cannot move queued work: a workflow_dispatch run's inputs are not
returned by the Actions API, so a cancelled run cannot be recreated elsewhere from its run object.
Routing stays in the Worker, which picks the less loaded pool when it dispatches
(worker/src/execution-pools.js, chooseExecutor).

Usage:
  GH_TOKEN=... python scripts/executor_balance.py [--slots-primary 20 --slots-secondary 20] [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PRIMARY = "HereLiesAz/workflows"
SECONDARY = "Azcamehere/workflows-overflow"
PENDING = ("queued", "pending", "waiting", "requested")
POOLS_JS = Path(__file__).resolve().parent.parent / "worker" / "src" / "execution-pools.js"


def controller_only() -> set[str]:
    """Workflow paths the Worker never sends to the secondary (single source: execution-pools.js)."""
    text = POOLS_JS.read_text()
    block = re.search(r"CONTROLLER_ONLY=new Set\(\[(.*?)\]\.map", text, re.S)
    if not block:
        raise SystemExit("CONTROLLER_ONLY not found in execution-pools.js")
    return {f".github/workflows/{name}.yml" for name in re.findall(r'"([^"]+)"', block.group(1))}


def gh(path: str) -> dict:
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if out.returncode:
        raise SystemExit(f"gh api {path} failed: {out.stderr.strip() or out.stdout.strip()}")
    return json.loads(out.stdout)


def count(repo: str, status: str) -> int:
    return int(gh(f"repos/{repo}/actions/runs?status={status}&per_page=1")["total_count"])


def snapshot(repo: str, slots: int) -> dict:
    pending = sum(count(repo, s) for s in PENDING)
    running = count(repo, "in_progress")
    return {"repository": repo, "pending": pending, "running": running,
            "slots": slots, "open_slots": max(0, slots - running)}


def plan(a: dict, b: dict, movable_a: int, movable_b: int) -> dict:
    """How many movable pending runs to shift so pending-per-slot is equal. Pure, no I/O.

    Moving n runs from the loaded pool hi to lo equalises (hi.pending-n)/hi.slots with
    (lo.pending+n)/lo.slots at n = (hi.pending*lo.slots - lo.pending*hi.slots)/(hi.slots+lo.slots),
    capped by how many of hi's pending runs are movable.
    """
    if a["slots"] <= 0 or b["slots"] <= 0:
        return {"from": None, "to": None, "move": 0}
    hi, lo, movable = (a, b, movable_a) if a["pending"] * b["slots"] >= b["pending"] * a["slots"] else (b, a, movable_b)
    n = (hi["pending"] * lo["slots"] - lo["pending"] * hi["slots"]) // (hi["slots"] + lo["slots"])
    n = max(0, min(n, movable))
    return {"from": hi["repository"] if n else None, "to": lo["repository"] if n else None, "move": n}


def movable(repo: str, excluded: set[str]) -> int:
    """Pending runs whose workflow the Worker may place on either pool."""
    total = 0
    for status in PENDING:
        page = 1
        while True:
            runs = gh(f"repos/{repo}/actions/runs?status={status}&per_page=100&page={page}")["workflow_runs"]
            total += sum(1 for r in runs
                         if r.get("event") == "workflow_dispatch"
                         and str(r.get("path", "")).split("@")[0] not in excluded)
            if len(runs) < 100:
                break
            page += 1
    return total


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--slots-primary", type=int, default=20, help="concurrent job limit of the primary account")
    ap.add_argument("--slots-secondary", type=int, default=20, help="concurrent job limit of the secondary account")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()
    excluded = controller_only()
    a, b = snapshot(PRIMARY, args.slots_primary), snapshot(SECONDARY, args.slots_secondary)
    result = plan(a, b, movable(PRIMARY, excluded), movable(SECONDARY, excluded))
    if args.json:
        print(json.dumps({"primary": a, "secondary": b, "plan": result}, indent=2))
        return 0
    for p in (a, b):
        print(f"{p['repository']}: pending {p['pending']}, running {p['running']}, open slots {p['open_slots']}/{p['slots']}")
    if result["move"]:
        print(f"imbalance: {result['move']} pending run(s) would move {result['from']} -> {result['to']}")
        print("not moved: queued dispatch inputs are not available from the Actions API; the Worker routes new work by pressure.")
    else:
        print("balanced: nothing to move")
    return 0


if __name__ == "__main__":
    sys.exit(main())
