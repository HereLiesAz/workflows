#!/usr/bin/env python3
"""Upstream Sync: admission of Lunch Heir's source file, the workflow's contract, and the merge step run for real.

The merge step's shell is extracted from the workflow and run against local repositories; only the
upstream URL is pointed at a local path instead of github.com.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from ruamel.yaml import YAML

import semantic_catalog
from test_workflow_policy import validation_errors_for_workflow

ROOT = Path(__file__).resolve().parents[1]
CENTRAL = ".github/workflows/upstream-sync.yml"
# sha256 of HereLiesAz/lunchheir:.github/workflows/upstream-sync.yml as reviewed.
LUNCHHEIR_SOURCE_SHA256 = "59c0443eed0557454ddc81cbc674dca3820846376d6073fd58323c6e1f4c803d"

TEXT = (ROOT / CENTRAL).read_text(encoding="utf-8")
DOC = YAML(typ="safe").load(TEXT)
SYNC = DOC["jobs"]["sync"]


def step(name: str) -> dict:
    for item in SYNC["steps"]:
        if item.get("name") == name:
            return item
    raise AssertionError(f"no step named {name!r}")


class AdmissionTests(unittest.TestCase):
    def test_lunchheir_source_is_bound_to_the_central_workflow(self):
        rule = semantic_catalog.SEMANTIC_WORKFLOWS[CENTRAL]
        self.assertEqual(DOC["name"], rule["name"])
        self.assertIn(LUNCHHEIR_SOURCE_SHA256, rule["source_hashes"])
        self.assertIn(rule["canonical_hash"], rule["source_hashes"])
        self.assertTrue(semantic_catalog.uses_purpose_profile(CENTRAL))
        self.assertTrue(semantic_catalog.uses_target_repository_name(CENTRAL))

    def test_central_workflow_meets_the_generalized_policy(self):
        self.assertEqual(validation_errors_for_workflow(CENTRAL), [])

    def test_profile_points_lunch_heir_at_lawnchair(self):
        profile = semantic_catalog.purpose_profile_for_source(LUNCHHEIR_SOURCE_SHA256)
        self.assertEqual(profile["upstream_repository"], "LawnchairLauncher/lawnchair")
        self.assertEqual(profile["upstream_branch"], "16-dev")
        self.assertEqual(profile["base_branch"], "16-dev")

    def test_the_daily_cron_is_on_the_gateway(self):
        gateway = YAML(typ="safe").load((ROOT / ".github/workflows/gateway.yml").read_text(encoding="utf-8"))
        crons = [item["cron"] for item in gateway["on"]["schedule"]] if "on" in gateway else [item["cron"] for item in gateway[True]["schedule"]]
        self.assertIn("23 5 * * *", crons)

    def test_central_workflow_names_no_target(self):
        self.assertNotIn("lunchheir", TEXT.lower())
        self.assertNotIn("lawnchair", TEXT.lower().replace("lawnchairlauncher/lawnchair", ""))

    def test_the_run_never_rewrites_history(self):
        self.assertNotIn("--force", TEXT)
        self.assertNotIn("push -f", TEXT)


class MergeStepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.upstream = self.root / "upstream"
        self.work = self.root / "work"
        self.target = self.work / "target"
        self.out = self.root / "out"
        self.out.write_text("")
        self.work.mkdir()
        self.git(self.upstream, "init", "-q", "-b", "main", create=True)
        self.write(self.upstream / "a.txt", "one\n")
        self.git(self.upstream, "add", "-A")
        self.git(self.upstream, "commit", "-qm", "base")
        subprocess.run(["git", "clone", "-q", str(self.upstream), str(self.target)], check=True)
        self.git(self.target, "config", "user.name", "t")
        self.git(self.target, "config", "user.email", "t@t")
        self.git(self.upstream, "config", "user.name", "t")
        self.git(self.upstream, "config", "user.email", "t@t")

    def git(self, cwd, *args, create=False):
        if create:
            Path(cwd).mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})

    def write(self, path, text):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text)

    def commit(self, repo, message):
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", message)

    def run_merge(self):
        script = step("Merge the upstream")["run"].replace('"https://github.com/${UPSTREAM}.git"', '"$UPSTREAM"')
        env = {**os.environ, "UPSTREAM": str(self.upstream), "UPSTREAM_BRANCH": "main",
               "BOT_NAME": "bot", "BOT_EMAIL": "bot@example.invalid", "GITHUB_OUTPUT": str(self.out),
               "GITHUB_REF_NAME": "main"}
        subprocess.run(["bash", "-c", script], cwd=self.target, env=env, check=True, capture_output=True, text=True)
        return dict(line.split("=", 1) for line in self.out.read_text().splitlines() if "=" in line)

    def test_already_current_changes_nothing(self):
        before = subprocess.run(["git", "-C", str(self.target), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        self.assertEqual(self.run_merge()["outcome"], "current")
        after = subprocess.run(["git", "-C", str(self.target), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        self.assertEqual(before, after)

    def test_clean_merge_is_committed_and_keeps_the_forks_workflows(self):
        self.write(self.target / ".github/workflows/ci.yml", "fork ci\n")
        self.commit(self.target, "fork workflow")
        self.write(self.upstream / "b.txt", "new upstream file\n")
        self.write(self.upstream / ".github/workflows/upstream-only.yml", "upstream workflow\n")
        self.commit(self.upstream, "upstream change")
        self.assertEqual(self.run_merge()["outcome"], "merged")
        self.assertEqual((self.target / "b.txt").read_text(), "new upstream file\n")
        self.assertFalse((self.target / ".github/workflows/upstream-only.yml").exists())
        self.assertEqual((self.target / ".github/workflows/ci.yml").read_text(), "fork ci\n")
        parents = subprocess.run(["git", "-C", str(self.target), "rev-list", "--parents", "-n", "1", "HEAD"],
                                 capture_output=True, text=True).stdout.split()
        self.assertEqual(len(parents), 3, "a real merge commit with two parents")

    def test_conflict_merges_nothing_and_lists_the_files(self):
        self.write(self.target / "a.txt", "fork edit\n")
        self.commit(self.target, "fork edit")
        head = subprocess.run(["git", "-C", str(self.target), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        self.write(self.upstream / "a.txt", "upstream edit\n")
        self.commit(self.upstream, "upstream edit")
        self.assertEqual(self.run_merge()["outcome"], "conflict")
        self.assertEqual((self.work / "conflicts.txt").read_text().split(), ["a.txt"])
        self.assertEqual(head, subprocess.run(["git", "-C", str(self.target), "rev-parse", "HEAD"], capture_output=True, text=True).stdout)
        self.assertEqual((self.target / "a.txt").read_text(), "fork edit\n")
        status = subprocess.run(["git", "-C", str(self.target), "status", "--porcelain"], capture_output=True, text=True).stdout
        self.assertEqual(status.strip(), "", "the aborted merge leaves a clean tree")

    def test_conflict_with_disabled_issues_reports_to_summary(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        log = self.root / "gh.log"
        fake_gh = bin_dir / "gh"
        fake_gh.write_text(
            "#!/usr/bin/env bash\n"
            f'echo "$*" >> "{log}"\n'
            'if [[ "$1" == "api" ]]; then echo "false"; exit 0; fi\n'
            'echo "should not call gh $*" >&2\n'
            "exit 1\n"
        )
        fake_gh.chmod(0o755)
        summary = self.root / "summary.md"
        summary.write_text("")
        (self.work / "conflicts.txt").write_text("src/Foo.kt\n")
        script = step("Open or update the conflict issue, or close it after a clean sync")["run"]
        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "GITHUB_STEP_SUMMARY": str(summary),
            "TARGET_REPOSITORY": "o/r",
            "OUTCOME": "conflict",
            "UPSTREAM": "u/r",
            "UPSTREAM_SHA": "deadbeef",
            "LABEL": "upstream-sync",
            "TITLE": "Upstream sync conflict",
            "RUN_URL": "https://example.invalid/run/1",
        }
        proc = subprocess.run(["bash", "-c", script], cwd=self.work, env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("::warning::Issues are disabled on o/r", proc.stdout)
        self.assertIn("src/Foo.kt", summary.read_text())
        self.assertEqual(log.read_text().splitlines(), ["api repos/o/r --jq .has_issues"])


if __name__ == "__main__":
    unittest.main()
