"""Outcome ledger and reporting scope regressions."""
import base64
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sync_repository_catalog import ApiError, CENTRAL_REPOSITORY, OWNER_ID
from workflow_outcomes import (
    BEGIN, END, binding_path, ledger_update, record_central_binding, render_readme,
)
from workflow_outcome_report import verify_target_token, validate_context, publish_terminal_check


class FakeGitHub:
    def __init__(self):
        self.records = {}
        self.calls = []

    def get_file(self, repo, path, ref):
        if path not in self.records:
            raise ApiError("GET fixture -> 404: missing")
        return json.dumps(self.records[path]), "fixture-sha"

    def json(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if method == "PUT":
            key = path.split("/contents/", 1)[1]
            self.records[key] = json.loads(base64.b64decode(payload["content"]))
        elif method == "GET":
            return {"status": "completed", "run_attempt": 2}
        return {}


class OutcomeTests(unittest.TestCase):
    def test_readme_preserves_custom_content_and_is_idempotent(self):
        manifest = {"repository": {"id": 123}, "workflows": {
            ".github/workflows/build.yml": {"status": "active", "name": "Build"},
            ".github/workflows/test.yml": {"status": "local", "name": "Test"},
            ".github/workflows/reuse.yml": {"status": "library"},
        }}
        existing = "# Original\n\n" + BEGIN + "\nold\n" + END + "\n\nKeep this.\n"
        result = render_readme(existing, manifest, "https://example.test")
        self.assertTrue(result.startswith("# Original\n\n"))
        self.assertTrue(result.endswith("\n\nKeep this.\n"))
        self.assertIn("| Build | Central |", result)
        self.assertIn("| Test | Local |", result)
        self.assertNotIn("reuse.yml", result)
        self.assertIn("workflow=.github%2Fworkflows%2Fbuild.yml&view=run", result)
        self.assertEqual(result, render_readme(result, manifest, "https://example.test"))

    def test_latest_does_not_regress_and_receipt_is_immutable(self):
        gh = FakeGitHub()
        newest = {"created_at": "2026-01-02T00:00:00Z", "run_id": "42", "attempt": "2"}
        older = {"created_at": "2026-01-01T00:00:00Z", "run_id": "41", "attempt": "1"}
        self.assertTrue(ledger_update(gh, "latest", newest, latest=True))
        self.assertFalse(ledger_update(gh, "latest", older, latest=True))
        self.assertEqual(gh.records["latest"], newest)
        self.assertTrue(ledger_update(gh, "receipt", {"done": True}))
        self.assertFalse(ledger_update(gh, "receipt", {"done": True}))
        with self.assertRaises(RuntimeError):
            ledger_update(gh, "receipt", {"done": False})

    def test_binding_uses_returned_run_id_and_closes_completion_race(self):
        gh = FakeGitHub()
        self.assertEqual(record_central_binding(
            gh, {"workflow_run_id": 42}, "HereLiesAz/demo", 123,
            ".github/workflows/build.yml", ".github/workflows/central.yml",
            {"sha": "a" * 40},
        ), "42")
        self.assertEqual(gh.records[binding_path(42)]["repository_id"], "123")
        self.assertEqual(gh.calls[-1], (
            "POST", "/repos/HereLiesAz/workflows/actions/workflows/workflow-outcome-report.yml/dispatches",
            {"ref": "main", "inputs": {"target_repository": "HereLiesAz/demo",
             "target_repository_id": "123", "execution_repository": CENTRAL_REPOSITORY,
             "run_id": "42", "run_attempt": "2"}},
        ))
        with self.assertRaises(ValueError):
            record_central_binding(gh, {}, "HereLiesAz/demo", 123,
                                   ".github/workflows/build.yml", ".github/workflows/central.yml", {})

    def test_reporter_rejects_cross_repo_binding(self):
        gh = FakeGitHub()
        gh.records[binding_path(42)] = {"repository": "HereLiesAz/other",
            "repository_id": "124", "central_run_id": "42"}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "registry" / "123"
            folder.mkdir(parents=True)
            (folder / "manifest.json").write_text(json.dumps({"repository": {
                "id": 123, "owner_id": OWNER_ID, "full_name": "HereLiesAz/demo"}}))
            with self.assertRaises(ValueError):
                validate_context(gh, repository="HereLiesAz/demo", repository_id=123,
                    execution=CENTRAL_REPOSITORY, run_id=42, attempt=2, root=root)

    def test_reporter_refuses_broad_token(self):
        class BroadToken:
            def json(self, method, path):
                return {"total_count": 2, "repositories": [{"id": 123}, {"id": 124}]}
        with self.assertRaises(RuntimeError):
            verify_target_token(BroadToken(), {"repository_id": "123"})

    def test_central_check_contains_exact_attempt_and_local_runs_need_no_extra_check(self):
        class Checks:
            def __init__(self):
                self.posts = []
            def json(self, method, path, payload=None):
                if method == "GET":
                    return {"check_runs": []}
                self.posts.append((path, payload))
        target = Checks()
        outcome = {"execution_repository": CENTRAL_REPOSITORY,
                   "repository": "HereLiesAz/demo", "target_sha": "a" * 40,
                   "run_id": "42", "attempt": "2", "conclusion": "cancelled",
                   "workflow_path": ".github/workflows/build.yml"}
        publish_terminal_check(target, outcome)
        self.assertEqual(len(target.posts), 1)
        path, check = target.posts[0]
        self.assertEqual(path, "/repos/HereLiesAz/demo/check-runs")
        self.assertEqual(check["conclusion"], "cancelled")
        self.assertEqual(check["details_url"], "https://github.com/HereLiesAz/workflows/actions/runs/42/attempts/2")
        self.assertIn("https://api.github.com/repos/HereLiesAz/workflows/actions/runs/42/attempts/2/logs",
                      check["output"]["summary"])
        publish_terminal_check(target, {**outcome, "execution_repository": "HereLiesAz/demo"})
        self.assertEqual(len(target.posts), 1)


if __name__ == "__main__":
    unittest.main()
