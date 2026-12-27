#!/usr/bin/env python3
"""Regression tests: Cloudflare git builds are capped at two per day (plain asserts, run from the repo root)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
gate = (ROOT / ".github/workflows/cloudflare-build-gate.yml").read_text(encoding="utf-8")

crons = re.findall(r"- cron: '([^']+)'", gate)
assert len(crons) == 1, crons
minute, hours, *rest = crons[0].split()
assert rest == ["*", "*", "*"] and re.fullmatch(r"\d+", minute), crons
assert len(hours.split(",")) == 2 and all(h.isdigit() for h in hours.split(",")), f"exactly two builds a day: {crons}"
assert "BUILD_BRANCH: cloudflare-deploy" in gate
assert "git push origin \"$main_sha:refs/heads/$BUILD_BRANCH\"" in gate, "promotion is a fast-forward of the build branch only"
assert "refs/heads/main" not in gate and "--force" not in gate
# Only files the Worker build compiles may trigger a promotion.
paths = re.search(r"WORKER_PATHS: '([^']+)'", gate).group(1)
for hit in ("worker/src/index.js", "wrangler.jsonc", "scripts/generate_event_consumers.py"):
    assert re.search(paths, hit), hit
for miss in ("registry/1/manifest.json", "docs/x.md", ".github/workflows/a.yml", "scripts/test_x.py"):
    assert not re.search(paths, miss), miss

# The gate is a controller operation, never routed to a target or the overflow pool.
path = ".github/workflows/cloudflare-build-gate.yml"
assert path in (ROOT / "scripts/audit_workflow_collection.py").read_text(encoding="utf-8")
assert path in (ROOT / "policy/workflow-policy.json").read_text(encoding="utf-8")
assert path in (ROOT / "worker/src/smart-cancel.js").read_text(encoding="utf-8")
assert '"cloudflare-build-gate"' in (ROOT / "worker/src/execution-pools.js").read_text(encoding="utf-8")
assert "cloudflare-build-gate.yml" in (ROOT / "worker/src/workflow-progress.js").read_text(encoding="utf-8")
print("cloudflare build gate ok")
