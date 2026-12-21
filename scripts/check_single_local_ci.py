#!/usr/bin/env python3
"""Enforce: each repository registers at most one local CI workflow.

A local CI workflow is a registry manifest entry with ``status: local`` and ``ci: true``
(runs in the target repository). Repositories that already exceeded the limit when the rule
was introduced are pinned in ``scripts/single_local_ci_baseline.json`` (repo id -> allowed
count). A baselined repository may shrink but never grow; any other repository may not
exceed one. Remove a baseline entry once the repository is down to one.

Usage: check_single_local_ci.py [--root DIR] [--baseline FILE] [--write-baseline]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

LIMIT = 1


def local_ci_paths(manifest: dict) -> list[str]:
    workflows = manifest.get("workflows") or {}
    return sorted(
        path
        for path, entry in workflows.items()
        if isinstance(entry, dict) and entry.get("status") == "local" and entry.get("ci") is True
    )


def collect(root: Path) -> dict[str, tuple[str, list[str]]]:
    found: dict[str, tuple[str, list[str]]] = {}
    for manifest_path in sorted((root / "registry").glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        paths = local_ci_paths(manifest)
        if len(paths) > LIMIT:
            name = (manifest.get("repository") or {}).get("full_name") or manifest_path.parent.name
            found[manifest_path.parent.name] = (name, paths)
    return found


def violations(found: dict[str, tuple[str, list[str]]], baseline: dict[str, int]) -> list[str]:
    errors = []
    for repo_id, (name, paths) in found.items():
        allowed = max(baseline.get(repo_id, LIMIT), LIMIT)
        if len(paths) > allowed:
            errors.append(
                f"{name} ({repo_id}) registers {len(paths)} local CI workflows (allowed {allowed}): " + ", ".join(paths)
            )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--write-baseline", action="store_true")
    args = parser.parse_args(argv)
    baseline_path = args.baseline or args.root / "scripts" / "single_local_ci_baseline.json"
    found = collect(args.root)
    if args.write_baseline:
        baseline_path.write_text(
            json.dumps({k: len(v[1]) for k, v in sorted(found.items())}, indent=2) + "\n", encoding="utf-8"
        )
        print(f"Pinned {len(found)} repositories in {baseline_path}")
        return 0
    baseline = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.is_file() else {}
    errors = violations(found, baseline)
    for error in errors:
        print(f"::error::{error}")
    print(f"{len(found)} repositories over the limit; {len(found) - len(errors)} pinned by the baseline")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
