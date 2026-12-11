"""Outcome ledger and reporting scope regressions."""
import base64
import json
import unittest

from sync_repository_catalog import ApiError
from workflow_outcomes import (
    BEGIN, END, binding_path, ledger_update, record_central_binding, render_readme,
    stage_readme, legacy_readme_cleanup, prepend_agents_guidance,
)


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

    def test_agents_guidance_prepend_is_lossless_and_idempotent(self):
        original = "# Local instructions\r\n\r\nKeep these spaces.  "
        result = prepend_agents_guidance(original)
        self.assertTrue(result.startswith("## Workflow outcomes and events\n\nBefore polling GitHub,"))
        self.assertTrue(result.endswith("\n\n" + original))
        self.assertIn("`subscribe_pr_activity`", result)
        self.assertIn("runs/<run-id>/<attempt>/", result)
        self.assertIn("A pending check is not a passing one.", result)
        self.assertEqual(prepend_agents_guidance(result), result)
        crlf = result.replace("\r\n", "\n").replace("\n", "\r\n")
        self.assertEqual(prepend_agents_guidance(crlf), crlf)
        missing = prepend_agents_guidance(None)
        self.assertEqual(prepend_agents_guidance(missing), missing)
        self.assertEqual(prepend_agents_guidance(""), missing)
        self.assertEqual(missing.splitlines()[-1], "- **Honesty:** if you could not run a check, say so. A pending check is not a passing one.")
        partial = "# Local\n\n## Workflow outcomes and events\n\nEdited notes."
        self.assertTrue(prepend_agents_guidance(partial).endswith("\n\n" + partial))

    def test_legacy_cleanup_preserves_exact_original_and_custom_text(self):
        generated = "# Repository automation\n\n" + BEGIN + "\nmanaged\n" + END + "\n"
        self.assertIsNone(legacy_readme_cleanup(generated, None, True))
        self.assertEqual(legacy_readme_cleanup(generated, "# Repository automation", True),
                         "# Repository automation")
        self.assertEqual(legacy_readme_cleanup(generated, None, False), "# Repository automation\n\n\n")
        original = "# Real documentation\n\nKeep whitespace.  "
        self.assertEqual(legacy_readme_cleanup(original + "\n\n" + BEGIN + "\nmanaged\n" + END + "\n",
                                              original, True), original)
        self.assertEqual(legacy_readme_cleanup(generated + "\nUser's addition\n", None, True),
                         "\n\nUser's addition\n")
        with self.assertRaises(ValueError):
            legacy_readme_cleanup(BEGIN + "\n", None, False)

    def test_stage_report_uses_nested_path_and_removes_only_proven_override(self):
        manifest = {"repository": {"id": 123}, "workflows": {}}
        generated = "# Repository automation\n\n" + BEGIN + "\nmanaged\n" + END + "\n"

        class ReadmeFixture:
            def get_file(self, repo, path, ref):
                if path == "README.md":
                    raise AssertionError("Root README must not be read or staged by normal sync")
                if path == ".github/README.md" and ref in ("head", "introduced"):
                    return generated, "fixture"
                if path == ".github/workflows/README.md" and ref == "head":
                    return "# Existing workflows guide\n", "fixture"
                raise ApiError("GET fixture -> 404: missing")

            def json(self, method, path):
                if method != "GET" or "/commits?" not in path:
                    raise AssertionError(path)
                return [{"sha": "introduced", "parents": [{"sha": "before"}],
                         "commit": {"message": "Centralize workflow bindings and version state [skip ci]"}}]

        staged = {}
        stage_readme(ReadmeFixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertEqual(set(staged), {".github/workflows/README.md", ".github/README.md", "AGENTS.md"})
        self.assertTrue(staged["AGENTS.md"][0].startswith("## Workflow outcomes and events\n"))
        self.assertTrue(staged[".github/workflows/README.md"][0].startswith("# Existing workflows guide\n"))
        self.assertIsNone(staged[".github/README.md"][0])

    def test_sync_repairs_missing_report_and_prepends_existing_agents_in_same_stage(self):
        manifest = {"repository": {"id": 123}, "workflows": {}}
        original = "# Existing AGENTS\n\nDo not remove.  "
        files = {"AGENTS.md": original}

        class Fixture:
            def get_file(self, repo, path, ref):
                if path not in files:
                    raise ApiError("GET fixture -> 404: missing")
                return files[path], "fixture"

        staged = {}
        stage_readme(Fixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertEqual(set(staged), {".github/workflows/README.md", "AGENTS.md"})
        self.assertTrue(staged["AGENTS.md"][0].endswith("\n\n" + original))
        files.update({path: value[0] for path, value in staged.items()})
        staged = {}
        stage_readme(Fixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertNotIn("AGENTS.md", staged)
        del files["AGENTS.md"]
        staged = {}
        stage_readme(Fixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertTrue(staged["AGENTS.md"][0].startswith("## Workflow outcomes and events\n"))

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
        notifications = []
        self.assertEqual(record_central_binding(
            gh, {"workflow_run_id": 42}, "HereLiesAz/demo", 123,
            ".github/workflows/build.yml", ".github/workflows/central.yml",
            {"sha": "a" * 40}, notify=lambda *args: notifications.append(args),
        ), "42")
        self.assertEqual(gh.records[binding_path(42)]["repository_id"], "123")
        self.assertEqual(notifications, [("42", 2)])
        self.assertEqual(gh.calls[-1], ("GET", "/repos/HereLiesAz/workflows/actions/runs/42", None))
        self.assertFalse(any(method == "POST" for method, _, _ in gh.calls))
        with self.assertRaises(ValueError):
            record_central_binding(gh, {}, "HereLiesAz/demo", 123,
                                   ".github/workflows/build.yml", ".github/workflows/central.yml", {})

if __name__ == "__main__":
    unittest.main()
