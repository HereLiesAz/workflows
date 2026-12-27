#!/usr/bin/env python3
"""Report-only: which repositories build the same Android code twice, and which can build it once.

A repository with both an active android-play-release and an active android-github-release binding
compiles twice per push. When both profiles build the same Gradle variant, the Play workflow can
publish the GitHub release from its own bundle (profile key github_release_after_play) and the
separate GitHub workflow becomes redundant. When the variants differ (a Play flavor versus a plain
release, different signing, different tasks) they cannot share one build.

Usage: android_release_overlap.py [--root DIR] [--json]
Never writes to the registry or any repository.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from semantic_catalog import purpose_profile_for_source  # noqa: E402

PLAY = ".github/workflows/android-play-release.yml"
GITHUB = ".github/workflows/android-github-release.yml"


def tasks(command: str) -> frozenset[str]:
    """The Gradle tasks a build command runs, minus tests and lint (they gate, they do not build)."""
    found = re.findall(r"(?<![\w-])((?::[\w-]+)+|(?:assemble|bundle)\w*)(?=\s|$)", command or "")
    return frozenset(t for t in found if re.search(r"(?:assemble|bundle)", t))


def properties(command: str) -> frozenset[str]:
    """Build-shaping -P flags. Version flags carry the same value in both builds, so they never differ."""
    flags = re.findall(r"-P([\w.]+)(?:=\S*)?", command or "")
    return frozenset(f for f in flags if f not in {"versionCode", "versionName", "versionBuild"})


def variant(task: str) -> str:
    return re.sub(r"^(?::[\w-]+:)?(?:assemble|bundle)", "", task.split(":")[-1]).lower()


def classify(play: dict, github: dict) -> tuple[str, str]:
    play_variants = {variant(t) for t in tasks(play.get("build_command", "./gradlew bundleRelease"))}
    github_variants = {variant(t) for t in tasks(github.get("build_command", "./gradlew assembleRelease"))}
    if play.get("github_release_after_play", "never") != "never":
        return "already-merged", "Play profile already publishes the GitHub release"
    play_flags = properties(play.get("build_command", ""))
    github_flags = properties(github.get("build_command", ""))
    if play_variants and play_variants == github_variants and play_flags != github_flags:
        return "different-variants", f"same task, but build flags differ: Play {sorted(play_flags)}, GitHub {sorted(github_flags)}"
    if play_variants and play_variants == github_variants:
        return "mergeable", f"both build the {sorted(play_variants)} variant"
    return "different-variants", f"Play builds {sorted(play_variants) or '?'}, GitHub builds {sorted(github_variants) or '?'}"


def collect(root: Path) -> list[dict]:
    rows = []
    for manifest_path in sorted((root / "registry").glob("*/manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = {
            entry.get("central_workflow"): entry
            for entry in (manifest.get("workflows") or {}).values()
            if isinstance(entry, dict) and entry.get("status") == "active"
        }
        if PLAY not in entries or GITHUB not in entries:
            continue
        play = purpose_profile_for_source(entries[PLAY].get("source_sha256", "")) or {}
        github = purpose_profile_for_source(entries[GITHUB].get("source_sha256", "")) or {}
        kind, why = classify(play, github)
        rows.append({"repository": (manifest.get("repository") or {}).get("full_name"), "verdict": kind, "why": why,
                     "same_signing": play.get("signing") == github.get("signing")})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = collect(args.root)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for verdict in ("mergeable", "different-variants", "already-merged"):
        group = [r for r in rows if r["verdict"] == verdict]
        print(f"{verdict}: {len(group)}")
        for row in group:
            print(f"  {row['repository']}: {row['why']}" + ("" if row["same_signing"] else " (signing differs)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
