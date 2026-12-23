"""Outcome ledger and reporting scope regressions."""
import base64
import json
import unittest

from sync_repository_catalog import ApiError
from workflow_outcomes import (
    AGENTS_GUIDANCE_V3,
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
        self.assertIn("`&view=json`", result)
        self.assertIn("`runs/1504479950/<run-id>/<attempt>/` (secondary)", result)
        self.assertIn("Local CI logs stay in native Actions.", result)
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

    def test_known_agents_prefix_migrates_without_duplicating_or_losing_text(self):
        # Exact historical guidance from the original starter, not derived from implementation.
        old = '## Workflow outcomes and events\n\nBefore polling GitHub, read what the repo already records.\n\n- **Where to look:** `.github/workflows/README.md` has a table with one outcome badge per workflow (Execution: Central or Local). Each badge URL on `workflows.hereliesaz.workers.dev` returns the latest outcome. Append `&view=run` for the run itself.\n- **Logs:** per-run `outcome.json` and `logs.zip` live on the `workflow-outcomes` branch under `runs/<run-id>/<attempt>/`. Fetch the branch and read them before guessing why a run failed. Central hand-off runs are trackers, not execution.\n- **Hooking in:** do not poll or sleep. Subscribe to the PR (`subscribe_pr_activity`). CI results, reviews and comments arrive as events. When nothing is left to do, end your turn. An event wakes you.\n- **Bots:** summaries and "review unavailable" notices are information, not tasks. Act only on a finding you have verified.\n- **Honesty:** if you could not run a check, say so. A pending check is not a passing one.'
        custom = "# Project instructions\r\n\r\nPreserve trailing spaces.  "
        newest = prepend_agents_guidance(None).rstrip("\n")
        for source in (old + "\n\n" + custom,
                       newest + "\n\n" + old + "\n\n" + custom):
            result = prepend_agents_guidance(source)
            self.assertEqual(result, newest + "\n\n" + custom)
            self.assertEqual(result.count("## Workflow outcomes and events"), 1)
            self.assertEqual(prepend_agents_guidance(result), result)
        self.assertEqual(prepend_agents_guidance(old + "\n"), newest + "\n")
        crlf = old.replace("\n", "\r\n") + "\r\n\r\n" + custom
        self.assertEqual(prepend_agents_guidance(crlf), newest.replace("\n", "\r\n") + "\r\n\r\n" + custom)
        edited = old.replace("Before polling GitHub", "Project-specific instructions before polling")
        self.assertTrue(prepend_agents_guidance(edited).endswith("\n\n" + edited))

    def test_agents_guidance_explains_central_workflows(self):
        text = prepend_agents_guidance(None)
        for needle in ("you MUST use the generalized workflows", "# workflow-policy: generalized-v1",
                       "Generalized workflow submission", "sync-repository-manual.yml", "`ci-status` branch",
                       "`workflow-outcomes`", "At most one local CI per repository", "should not ask for it"):
            self.assertIn(needle, text)
        # The previous guidance migrates without losing repository-authored text.
        previous = AGENTS_GUIDANCE_V3 + "\n\n# Mine\n"
        self.assertEqual(prepend_agents_guidance(previous), text.rstrip("\n") + "\n\n# Mine\n")

    def test_other_agent_files_are_extended_and_claude_imports_agents(self):
        manifest = {"repository": {"id": 1}, "workflows": {}}
        files = {"GEMINI.md": "# Gemini\n", ".github/copilot-instructions.md": "Be kind.  "}

        class Fixture:
            def get_file(self, repo, path, ref):
                if path not in files:
                    raise ApiError("GET fixture -> 404: missing")
                return files[path], "fixture"

            def json(self, method, path):
                if "/contents/.agent" in path:
                    return [{"name": "rules"}]
                raise ApiError("GET fixture -> 404: missing")

        staged = {}
        stage_readme(Fixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertEqual(staged["CLAUDE.md"][0], "@AGENTS.md\n")
        self.assertTrue(staged["GEMINI.md"][0].endswith("\n\n# Gemini\n"))
        self.assertTrue(staged[".github/copilot-instructions.md"][0].endswith("\n\nBe kind.  "))
        self.assertTrue(staged[".agent/rules/central-workflows.md"][0].startswith("## Workflow outcomes and events"))
        files.update({path: value[0] for path, value in staged.items()})
        staged = {}
        stage_readme(Fixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertEqual(set(staged) - {".github/workflows/README.md"}, set())
        # An existing .claude/CLAUDE.md suppresses the root import file.
        files.pop("CLAUDE.md")
        files[".claude/CLAUDE.md"] = "# Claude\n"
        staged = {}
        stage_readme(Fixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertNotIn("CLAUDE.md", staged)
        self.assertIn(".claude/CLAUDE.md", staged)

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
                if "/contents/.agent" in path:
                    raise ApiError("GET fixture -> 404: missing")
                if method != "GET" or "/commits?" not in path:
                    raise AssertionError(path)
                return [{"sha": "introduced", "parents": [{"sha": "before"}],
                         "commit": {"message": "Centralize workflow bindings and version state [skip ci]"}}]

        staged = {}
        stage_readme(ReadmeFixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertEqual(set(staged), {".github/workflows/README.md", ".github/README.md", "AGENTS.md", "CLAUDE.md"})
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

            def json(self, method, path):
                raise ApiError("GET fixture -> 404: missing")

        staged = {}
        stage_readme(Fixture(), "HereLiesAz/example", "head", manifest, staged)
        self.assertEqual(set(staged), {".github/workflows/README.md", "AGENTS.md", "CLAUDE.md"})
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
