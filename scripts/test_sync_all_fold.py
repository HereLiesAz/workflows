#!/usr/bin/env python3
"""Run the real shard-folding loop of sync-all-repositories.yml against throwaway git repositories."""
from __future__ import annotations

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/sync-all-repositories.yml"


def fold_loop() -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index("          declare -A folded_paths=()")
    end = text.index('          if [[ "$SYNC_RESULT" == "success"', start)
    return textwrap.dedent(text[start:end])


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class FoldTest(unittest.TestCase):
    def run_fold(self, shard_edits, main_edit=None):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            git(root, "init", "-q", "-b", "main")
            git(root, "config", "user.email", "t@example.com")
            git(root, "config", "user.name", "t")
            (root / "shared.txt").write_text("one\n")
            (root / "other.txt").write_text("two\n")
            git(root, "add", "-A")
            git(root, "commit", "-qm", "base")
            git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
            branches = []
            for index, edit in enumerate(shard_edits):
                git(root, "checkout", "-q", "-B", f"s{index}", "main")
                edit(root)
                git(root, "add", "-A")
                git(root, "commit", "-qm", f"shard {index}")
                git(root, "update-ref", f"refs/remotes/origin/s{index}", "HEAD")
                branches.append(f"s{index}")
            if main_edit is not None:
                git(root, "checkout", "-q", "main")
                main_edit(root)
                git(root, "add", "-A")
                git(root, "commit", "-qm", "concurrent main update")
                git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
            git(root, "checkout", "-q", "-B", "main", "origin/main")
            script = "set -euo pipefail\nbranches=(" + " ".join(branches) + ")\n" + fold_loop()
            result = subprocess.run(["bash", "-c", script], cwd=root, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ))
            files = {f.name: f.read_text() for f in root.iterdir() if f.is_file()}
            return result, files


    def test_shard_branches_start_from_main_not_the_dispatch_ref(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('base_sha="$(git rev-parse origin/main)"', source)
        self.assertIn('origin "$base_sha:$ref"', source)
        self.assertNotIn('$GITHUB_SHA:$ref', source)

    def test_two_shards_deleting_the_same_path_fold_cleanly(self):
        delete = lambda root: (root / "shared.txt").unlink()
        result, files = self.run_fold([delete, delete])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("shared.txt", files)

    def test_delete_versus_edit_is_still_a_conflict(self):
        result, _ = self.run_fold([lambda r: (r / "shared.txt").unlink(),
                                   lambda r: (r / "shared.txt").write_text("changed\n")])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("different final states", result.stdout)


    def test_concurrent_main_edit_to_same_path_is_a_conflict(self):
        shard_edit = lambda root: (root / "shared.txt").write_text("shard change\\n")
        main_edit = lambda root: (root / "shared.txt").write_text("main change\\n")
        result, _ = self.run_fold([shard_edit], main_edit=main_edit)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Concurrent main change conflicts", result.stdout)

    def test_concurrent_main_edit_to_an_unrelated_path_is_preserved(self):
        shard_edit = lambda root: (root / "shared.txt").write_text("shard change\\n")
        main_edit = lambda root: (root / "other.txt").write_text("main change\\n")
        result, files = self.run_fold([shard_edit], main_edit=main_edit)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(files["shared.txt"], "shard change\\n")
        self.assertEqual(files["other.txt"], "main change\\n")

    def test_identical_edits_and_distinct_edits_fold(self):
        edit = lambda root: (root / "shared.txt").write_text("same\n")
        other = lambda root: (root / "other.txt").write_text("x\n")
        result, files = self.run_fold([edit, edit, other])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(files["shared.txt"], "same\n")


if __name__ == "__main__":
    unittest.main()
