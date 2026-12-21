#!/usr/bin/env python3
"""Regression tests for scripts/check_single_local_ci.py (plain asserts)."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import check_single_local_ci as c


def ci(n: int) -> dict:
    return {f".github/workflows/ci{i}.yml": {"status": "local", "ci": True} for i in range(n)}


def build(root: Path, repo_id: str, workflows: dict) -> None:
    d = root / "registry" / repo_id
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(
        json.dumps({"repository": {"full_name": f"o/{repo_id}"}, "workflows": workflows}), encoding="utf-8"
    )


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    build(root, "1", ci(1))
    build(root, "2", {**ci(1), "a.yml": {"status": "active"}, "b.yml": {"status": "local"}})
    build(root, "3", ci(2))
    build(root, "4", ci(3))
    found = c.collect(root)
    assert set(found) == {"3", "4"}, found
    assert len(c.violations(found, {})) == 2
    assert c.violations(found, {"3": 2, "4": 3}) == []
    assert len(c.violations(found, {"3": 2, "4": 2})) == 1  # baselined repos may not grow
    assert c.violations(found, {"3": 1}) != []  # baseline never allows less than the limit's own check
    (root / "scripts").mkdir()
    assert c.main(["--root", str(root)]) == 1
    assert c.main(["--root", str(root), "--write-baseline"]) == 0
    assert c.main(["--root", str(root)]) == 0
    build(root, "5", ci(2))
    assert c.main(["--root", str(root)]) == 1  # a new violator fails

print("ok")
