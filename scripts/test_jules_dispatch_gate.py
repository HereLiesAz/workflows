#!/usr/bin/env python3
"""jules-dispatch starts a PR-creating session from issue text: the issue path must be author-gated.

The test executes the workflow's real request-classification script with a stub `gh`, so inverting or
dropping the author gate changes the observed `command` and fails here (a substring check on the
source text would not).
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/jules-dispatch.yml"
OPEN = "python - <<'PY'\n"


def classifier() -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index(OPEN) + len(OPEN)
    end = text.index("\n          PY\n", start)
    return textwrap.dedent(text[start:end]) + "\n"


STUB_GH = """#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if args[:2] == ["label", "list"]:
    print(json.dumps([{"name": "bug"}]))
elif args[0] == "api" and args[1].count("/") == 2:
    print(json.dumps({"default_branch": "main"}))
else:
    print(json.dumps({}))
"""


def classify(issue_user_type: str, association: str, action: str = "opened") -> str:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(STUB_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
        output = root / "output"
        output.touch()
        event = {"action": action, "issue": {
            "number": 7, "title": "t", "body": "do something", "user": {"type": issue_user_type},
            "author_association": association}}
        env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "TARGET_EVENT_JSON": json.dumps(event),
            "TARGET_INPUTS_JSON": "{}",
            "TARGET_EVENT_NAME": "issues",
            "TARGET_REPOSITORY": "HereLiesAz/example",
            "TARGET_ACTOR": "someone",
            "GITHUB_OUTPUT": str(output),
        }
        subprocess.run(["python3", "-I", "-c", classifier()], cwd=root, env=env, check=True,
                       stdout=subprocess.DEVNULL)
        return dict(line.split("=", 1) for line in output.read_text().splitlines())["command"]


class JulesDispatchGateTest(unittest.TestCase):
    def test_owner_member_and_collaborator_issues_start_a_session(self):
        for association in ("OWNER", "MEMBER", "COLLABORATOR"):
            self.assertEqual(classify("User", association), "triage", association)

    def test_outsider_issues_never_start_a_session(self):
        for association in ("NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "FIRST_TIMER", ""):
            self.assertEqual(classify("User", association), "ignore", association)

    def test_bot_authored_issues_never_start_a_session(self):
        self.assertEqual(classify("Bot", "OWNER"), "ignore")

    def test_only_opened_and_reopened_start_a_session(self):
        self.assertEqual(classify("User", "OWNER", action="edited"), "ignore")


if __name__ == "__main__":
    unittest.main()
