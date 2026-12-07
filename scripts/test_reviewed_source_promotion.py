#!/usr/bin/env python3
"""Reviewed Source Promotion: admission of azphalt's SearchA2A promoter, and the workflow's contract.

The azphalt source itself is not in this repository, so the admitted hash is pinned here: a changed
promote-searcha2a.yml must be re-reviewed, exactly like the blob it replaces. The shell steps that
write to the target are run for real against a local bare repository with a stubbed `gh`.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from ruamel.yaml import YAML

import semantic_catalog
from dispatch_schedule import schedule_crons
from test_workflow_policy import validation_errors_for_workflow

ROOT = Path(__file__).resolve().parents[1]
CENTRAL = ".github/workflows/reviewed-source-promotion.yml"
# sha256 of HereLiesAz/azphalt:.github/workflows/promote-searcha2a.yml as reviewed (see sync_repository_catalog.sha256_text).
AZPHALT_SOURCE_SHA256 = "ca4010a07b5d7174fde62c877348cb59078b105cf81964a57c1463983eed68c4"

DOC = YAML(typ="safe").load((ROOT / CENTRAL).read_text(encoding="utf-8"))
TEXT = (ROOT / CENTRAL).read_text(encoding="utf-8")
PROPOSE = DOC["jobs"]["propose"]


def step(name: str) -> dict:
    for item in PROPOSE["steps"]:
        if item.get("name") == name:
            return item
    raise AssertionError(f"no step named {name!r}")


class AdmissionTests(unittest.TestCase):
    def test_source_is_bound_to_the_central_workflow(self):
        self.assertEqual(semantic_catalog.reviewed_override_for_source(AZPHALT_SOURCE_SHA256), CENTRAL)
        self.assertTrue(semantic_catalog.uses_purpose_profile(CENTRAL))
        self.assertTrue(semantic_catalog.uses_target_repository_name(CENTRAL))
        rule = semantic_catalog.SEMANTIC_WORKFLOWS[CENTRAL]
        self.assertEqual(DOC["name"], rule["name"])
        self.assertIn(rule["canonical_hash"], rule["source_hashes"])

    def test_central_workflow_meets_the_generalized_policy(self):
        self.assertEqual(validation_errors_for_workflow(CENTRAL), [])

    def test_profile_keeps_azphalt_behaviour(self):
        profile = semantic_catalog.purpose_profile_for_source(AZPHALT_SOURCE_SHA256)
        self.assertEqual(profile["promoter_repository"], "HereLiesAz/searcha2a")
        self.assertEqual(profile["promoter_ref"], "main")
        self.assertEqual(profile["promoter_path"], ".searcha2a")
        self.assertEqual(profile["python_version"], "3.12")
        self.assertEqual(profile["node_version"], "26")
        self.assertIs(profile["require_package_signing_key"], True)
        self.assertEqual(profile["branch"], "automation/verified-a2a")
        self.assertEqual(profile["base_branch"], "main")
        self.assertEqual(profile["stage_paths"], ["submissions/"])
        self.assertEqual(
            profile["generate_command"],
            "python3 .searcha2a/src/azphalt_promote.py --submissions submissions --max-new 12",
        )
        self.assertEqual(
            profile["test_command"].splitlines(),
            [
                "python3 -m unittest discover -s .searcha2a/tests -p 'test_azphalt_promote.py' -v",
                "python3 -m unittest discover -s .searcha2a/tests -p 'test_discover.py' -v",
            ],
        )
        self.assertEqual(
            profile["validate_command"].splitlines(),
            [
                "corepack enable",
                "pnpm install --frozen-lockfile",
                "pnpm --filter '@azphalt/submit-check...' build",
                "pnpm --filter @azphalt/submit-check validate",
            ],
        )

    def test_gateway_fires_the_original_schedule(self):
        gateway = YAML(typ="safe").load((ROOT / ".github/workflows/gateway.yml").read_text(encoding="utf-8"))
        on_value = gateway.get("on", gateway.get(True))
        crons = {str(item["cron"]).strip() for item in on_value["schedule"]}
        self.assertIn("47 4 * * *", crons)
        self.assertTrue(callable(schedule_crons))

    def test_workflow_hard_codes_no_target(self):
        for needle in ("searcha2a", "azphalt_promote", "verified-a2a", "submit-check", "submissions"):
            self.assertNotIn(needle, TEXT.lower(), needle)


class IsolationTests(unittest.TestCase):
    def test_target_code_runs_without_a_token(self):
        self.assertFalse(any("secrets." in str(value) for value in (PROPOSE.get("env") or {}).values()))
        self.assertEqual(PROPOSE["permissions"], {"contents": "read"})
        checkout = step("Check out the target repository")
        self.assertIs(checkout["with"]["persist-credentials"], False)
        for name in ("Check the promoter", "Generate candidate source", "Validate the generated source"):
            item = step(name)
            self.assertNotIn("secrets.", json.dumps(item), name)
            self.assertNotIn("GH_TOKEN", json.dumps(item), name)
        with_token = [
            item.get("name") or item.get("uses")
            for item in PROPOSE["steps"]
            if "secrets.GH_TOKEN" in json.dumps(item)
        ]
        self.assertEqual(
            with_token,
            ["Check out the target repository", "Skip while a promotion is under review", "Create reviewed proposal PR"],
        )

    def test_promoter_is_fetched_as_public_data_without_a_token(self):
        run = step("Check out the promoter as data")["run"]
        self.assertNotIn("GH_TOKEN", run)
        self.assertIn('"$(jq -r \'.private\' <<<"$meta")" == "false"', run)
        self.assertIn("103241502", run)

    def test_signing_key_gate_is_in_the_preflight_and_named(self):
        preflight = DOC["jobs"]["policy_secret_preflight"]
        self.assertIn("inputs.target_repository_name", preflight["environment"])
        self.assertIn("Missing required secret AZPHALT_PACKAGE_SIGNING_KEY", preflight["steps"][0]["run"])
        for job_id in ("central_check_start", "propose", "central_check_finish"):
            self.assertNotIn("AZPHALT_PACKAGE_SIGNING_KEY", json.dumps(DOC["jobs"][job_id]), job_id)


class ShellStepTests(unittest.TestCase):
    """Run the workflow's own shell for the steps that read the profile or write to the target."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.profile = json.dumps(semantic_catalog.purpose_profile_for_source(AZPHALT_SOURCE_SHA256))
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(
            "#!/usr/bin/env bash\n"
            'echo "$@" >> "$GH_STUB_LOG"\n'
            'if [[ "$1 $2" == "pr list" ]]; then printf "%s" "${GH_STUB_OPEN_PR:-}"; fi\n'
            "exit 0\n",
            encoding="utf-8",
        )
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.log = self.tmp / "gh.log"
        self.log.write_text("")
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.tmp / "home"),
            "GH_STUB_LOG": str(self.log),
            "PROFILE_JSON": self.profile,
            "TARGET_REPOSITORY": "OWNER/example",
            "GH_TOKEN": "not-a-real-token",
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        (self.tmp / "home").mkdir()
        self.origin = self.tmp / "origin.git"
        self._git(self.tmp, "init", "--bare", "--initial-branch=main", str(self.origin))
        seed = self.tmp / "seed"
        self._git(self.tmp, "clone", str(self.origin), str(seed))
        (seed / "README.md").write_text("seed\n")
        (seed / "submissions").mkdir()
        (seed / "submissions" / ".keep").write_text("")
        self._git(seed, "add", "README.md", "submissions")
        self._git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-m", "seed")
        self._git(seed, "push", "origin", "HEAD:main")
        self.target = self.tmp / "target"
        self._git(self.tmp, "clone", str(self.origin), str(self.target))

    def _git(self, cwd: Path, *args: str) -> str:
        env = dict(os.environ, HOME=str(self.tmp), GIT_CONFIG_NOSYSTEM="1")
        return subprocess.run(
            ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
        ).stdout

    def _run(self, name: str, **extra: str) -> subprocess.CompletedProcess:
        env = dict(self.env, **extra)
        return subprocess.run(
            ["bash", "-c", step(name)["run"]], cwd=self.target, env=env, capture_output=True, text=True
        )

    def _write_submission(self, name: str = "agent.json") -> None:
        (self.target / "submissions").mkdir(exist_ok=True)
        (self.target / "submissions" / name).write_text('{"id": "x"}\n')

    def test_open_proposal_pull_request_skips_the_run(self):
        output = self.tmp / "output"
        result = self._run("Skip while a promotion is under review", GH_STUB_OPEN_PR="12", GITHUB_OUTPUT=str(output))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output.read_text().strip(), "skip=true")
        self.assertIn("pr list --repo OWNER/example --state open --head automation/verified-a2a", self.log.read_text())
        output.write_text("")
        self._run("Skip while a promotion is under review", GITHUB_OUTPUT=str(output))
        self.assertEqual(output.read_text().strip(), "skip=false")

    def test_new_source_is_pushed_to_the_automation_branch_and_proposed(self):
        self._write_submission()
        result = self._run("Create reviewed proposal PR")
        self.assertEqual(result.returncode, 0, result.stderr)
        branches = self._git(self.origin, "branch", "--list", "automation/verified-a2a")
        self.assertIn("automation/verified-a2a", branches)
        self.assertEqual(
            self._git(self.origin, "log", "-1", "--format=%an|%s", "automation/verified-a2a").strip(),
            "Azphalt A2A Promotion Bot|chore: propose publisher-verified A2A agent headers",
        )
        self.assertIn("submissions/agent.json", self._git(self.origin, "ls-tree", "-r", "--name-only", "automation/verified-a2a"))
        logged = self.log.read_text()
        self.assertIn("auth setup-git", logged)
        self.assertIn("pr create --repo OWNER/example --base main --head automation/verified-a2a", logged)
        # Main is never touched.
        self.assertNotIn("agent.json", self._git(self.origin, "ls-tree", "-r", "--name-only", "main"))

    def test_nothing_new_opens_nothing(self):
        result = self._run("Create reviewed proposal PR")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._git(self.origin, "branch", "--list", "automation/verified-a2a").strip(), "")
        self.assertNotIn("pr create", self.log.read_text())

    def test_only_staged_paths_are_proposed(self):
        self._write_submission()
        (self.target / "stray.txt").write_text("not proposed\n")
        self.assertEqual(self._run("Create reviewed proposal PR").returncode, 0)
        tree = self._git(self.origin, "ls-tree", "-r", "--name-only", "automation/verified-a2a")
        self.assertIn("submissions/agent.json", tree)
        self.assertNotIn("stray.txt", tree)

    def test_existing_branch_is_updated_with_lease_not_overwritten_blindly(self):
        self._write_submission("first.json")
        self.assertEqual(self._run("Create reviewed proposal PR").returncode, 0)
        before = self._git(self.origin, "rev-parse", "automation/verified-a2a").strip()
        shutil.rmtree(self.target)
        self._git(self.tmp, "clone", str(self.origin), str(self.target))
        self._write_submission("second.json")
        result = self._run("Create reviewed proposal PR")
        self.assertEqual(result.returncode, 0, result.stderr)
        after = self._git(self.origin, "rev-parse", "automation/verified-a2a").strip()
        self.assertNotEqual(before, after)
        self.assertIn("second.json", self._git(self.origin, "ls-tree", "-r", "--name-only", "automation/verified-a2a"))

    def test_missing_profile_keys_fail_closed(self):
        self._write_submission()
        result = self._run("Create reviewed proposal PR", PROFILE_JSON="{}")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stage_paths", result.stderr + result.stdout)
        result = self._run("Generate candidate source", PROFILE_JSON="{}")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("generate_command", result.stderr + result.stdout)

    def test_generation_commands_run_from_the_profile(self):
        profile = json.dumps({"generate_command": "mkdir -p submissions && echo made > submissions/g.json"})
        result = self._run("Generate candidate source", PROFILE_JSON=profile)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / "submissions" / "g.json").is_file())
        # A failing command fails the run instead of proposing partial output.
        failing = json.dumps({"generate_command": "echo ok; false; echo unreachable"})
        self.assertNotEqual(self._run("Generate candidate source", PROFILE_JSON=failing).returncode, 0)

    def test_preflight_requires_the_signer_only_when_the_profile_says_so(self):
        run = DOC["jobs"]["policy_secret_preflight"]["steps"][0]["run"]
        base = {
            "PATH": os.environ["PATH"],
            "REQUIRED_GH_TOKEN": "t",
            "REQUIRED_GH_APP_ID": "1",
            "REQUIRED_GH_PRIVATE_KEY": "k",
            "REQUIRED_AZPHALT_PACKAGE_SIGNING_KEY": "",
        }
        required = subprocess.run(["bash", "-c", run], env=dict(base, PROFILE_JSON=self.profile), capture_output=True, text=True)
        self.assertNotEqual(required.returncode, 0)
        self.assertIn("Missing required secret AZPHALT_PACKAGE_SIGNING_KEY", required.stdout + required.stderr)
        optional = subprocess.run(["bash", "-c", run], env=dict(base, PROFILE_JSON="{}"), capture_output=True, text=True)
        self.assertEqual(optional.returncode, 0, optional.stderr)
        present = subprocess.run(
            ["bash", "-c", run],
            env=dict(base, PROFILE_JSON=self.profile, REQUIRED_AZPHALT_PACKAGE_SIGNING_KEY="s"),
            capture_output=True,
            text=True,
        )
        self.assertEqual(present.returncode, 0, present.stderr)


if __name__ == "__main__":
    unittest.main()
