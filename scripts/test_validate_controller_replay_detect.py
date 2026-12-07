#!/usr/bin/env python3
"""The Play replay detection must compare against the last validated push, not just the pushed parent."""
from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/validate-controller.yml"


def detect_script() -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index("      - name: Detect publisher or recovery runner changes")
    run = text.index("        run: |\n", start) + len("        run: |\n")
    end = text.index("\n\n", run)
    return textwrap.dedent(text[run:end])


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.strip()


def commit(root: Path, name: str, path: str) -> str:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(name)
    git(root, "add", "-A")
    git(root, "commit", "-qm", name)
    return git(root, "rev-parse", "HEAD")


class ReplayDetectTest(unittest.TestCase):
    def run_detect(self, last_success: str | None, before_key: str, history: list[tuple[str, str]]) -> str:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "repo"
            root.mkdir()
            git(root, "init", "-q", "-b", "main")
            git(root, "config", "user.email", "t@example.com")
            git(root, "config", "user.name", "t")
            shas = {name: commit(root, name, path) for name, path in history}
            bin_dir = Path(raw) / "bin"
            bin_dir.mkdir()
            gh = bin_dir / "gh"
            answer = shas[last_success] if last_success else ""
            gh.write_text(f"#!/bin/sh\n{'echo ' + answer if answer else 'exit 1'}\n")
            gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
            output = Path(raw) / "output"
            output.touch()
            env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                   "BEFORE_SHA": shas[before_key], "GITHUB_SHA": git(root, "rev-parse", "HEAD"),
                   "GITHUB_REPOSITORY": "HereLiesAz/workflows", "GITHUB_OUTPUT": str(output), "GH_TOKEN": "x"}
            subprocess.run(["bash", "-c", detect_script()], cwd=root, env=env, check=True)
            return output.read_text().strip()

    HISTORY = [("p0", "README.md"), ("p1", ".github/workflows/android-play-release.yml"), ("p2", "docs/x.md")]

    def test_a_publisher_change_in_a_cancelled_push_is_still_replayed(self):
        # P1 changed the publisher but its run was cancelled by P2; P2's parent is P1.
        self.assertEqual(self.run_detect("p0", "p1", self.HISTORY), "replay=true")

    def test_falls_back_to_the_pushed_parent_when_no_validated_run_is_known(self):
        self.assertEqual(self.run_detect(None, "p1", self.HISTORY), "replay=false")

    def test_no_publisher_change_since_the_last_validated_push(self):
        history = [("p0", "README.md"), ("p1", "docs/a.md"), ("p2", "docs/b.md")]
        self.assertEqual(self.run_detect("p0", "p1", history), "replay=false")


if __name__ == "__main__":
    unittest.main()
