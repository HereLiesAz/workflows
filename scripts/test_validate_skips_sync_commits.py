#!/usr/bin/env python3
"""Regression test: validate-controller skips only the sync bot's generated commits (plain asserts, from the repo root)."""
from __future__ import annotations

import re
from pathlib import Path

text = Path(".github/workflows/validate-controller.yml").read_text(encoding="utf-8")
job = text[text.index("\n  validate:\n"):text.index("    steps:", text.index("\n  validate:\n"))]
condition = re.search(r"    if: \$\{\{ (.+) \}\}", job).group(1)

BOT = "github.actor == 'github-actions[bot]'"
MESSAGE = "startsWith(github.event.head_commit.message, 'Apply repository workflow sync atomically')"
assert condition == f"!(github.event_name == 'push' && {BOT} && {MESSAGE})", condition


def runs(event: str, actor: str, message: str) -> bool:
    """The condition, evaluated in Python for the cases that matter."""
    skipped = event == "push" and actor == "github-actions[bot]" and message.startswith("Apply repository workflow sync atomically")
    return not skipped


assert not runs("push", "github-actions[bot]", "Apply repository workflow sync atomically")
assert runs("push", "HereLiesAz", "Apply repository workflow sync atomically")  # a person's push validates
assert runs("push", "github-actions[bot]", "Sync workflow catalog for x")  # catalog commits carry Worker files
assert runs("pull_request", "github-actions[bot]", "Apply repository workflow sync atomically")
assert runs("workflow_dispatch", "github-actions[bot]", "")
# Dependents wait for validate, so they skip with it instead of deploying unvalidated code.
for job_name in ("replay-failed-play", "deploy-gateway-worker"):
    block = text[text.index(f"\n  {job_name}:\n"):]
    assert "needs: validate" in block.split("\n  ")[1] or "needs: validate" in block[:300], job_name
print("validate skips only the sync bot's generated commits")
