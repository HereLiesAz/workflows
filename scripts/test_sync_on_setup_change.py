#!/usr/bin/env python3
"""A push that changes a repository's workflow setup requests a sync of that repository."""
from __future__ import annotations

from pathlib import Path

from dispatch_request import _request_sync_if_setup_changed, _changed_files


class FakeGitHub:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    def json(self, method: str, path: str, body=None):
        self.calls.append((method, path, body))
        return None


def run(ref: str, changed: list[str] | None):
    gh = FakeGitHub()
    result = _request_sync_if_setup_changed(gh, "HereLiesAz/example", "main", {"ref": ref}, changed)
    return result, gh.calls


# Workflow files or the request menu changed on the default branch: sync that repository.
for path in (".github/workflows/deploy.yml", ".github/workflow-request.yml", ".github/workflows/README.md", "AGENTS.md"):
    result, calls = run("refs/heads/main", ["src/app.js", path])
    assert result and result["changed"] == [path], result
    assert calls == [(
        "POST",
        "/repos/HereLiesAz/workflows/actions/workflows/sync-repository.yml/dispatches",
        {"ref": "main", "inputs": {"repository": "HereLiesAz/example"}},
    )], calls

# Other branches and unrelated files never request a sync.
for ref, changed in (
    ("refs/heads/feature", [".github/workflows/deploy.yml"]),
    ("refs/heads/main", ["src/app.js", ".github/ISSUE_TEMPLATE/bug.yml"]),
    ("refs/heads/main", ["docs/AGENTS.md", "AGENTS.md.bak"]),
    ("refs/heads/feature", ["AGENTS.md"]),
    ("refs/tags/v1", [".github/workflows/deploy.yml"]),
):
    result, calls = run(ref, changed)
    assert result is None and calls == [], (ref, changed)

# A merge webhook with omitted paths must recover a deletion from the compare API.
class CompareGitHub(FakeGitHub):
    def json(self, method, path, body=None):
        assert method == "GET" and "/compare/" in path
        return {"files": [{"filename": "AGENTS.md", "status": "removed"},
                          {"filename": "docs/old.md", "previous_filename": ".github/workflows/README.md"}]}

merge = {"ref": "refs/heads/main", "before": "a" * 40, "after": "b" * 40,
         "size": 1, "commits": [{"added": [], "modified": [], "removed": []}],
         "head_commit": {"added": [], "modified": [], "removed": []}}
changed = _changed_files(CompareGitHub(), "HereLiesAz/example", "push", merge)
assert changed == [".github/workflows/README.md", "AGENTS.md", "docs/old.md"], changed
result, calls = run("refs/heads/main", changed)
assert result and result["changed"] == [".github/workflows/README.md", "AGENTS.md"] and len(calls) == 1
# Unknown file lists (compare API failure, malformed response, or the 300-file
# compare cap) must never trigger an account-level repository sync.
for ref in ("refs/heads/main", "refs/heads/feature"):
    result, calls = run(ref, None)
    assert result is None and calls == [], (ref, result, calls)

# A known empty or unrelated file list also does not trigger a sync.
for changed in ([], ["src/app.js", "docs/README.md"]):
    result, calls = run("refs/heads/main", changed)
    assert result is None and calls == [], (changed, result, calls)

# The controller workflow acknowledges its main-branch push check without running
# account-wide sync; real work remains schedule/workflow_dispatch only.
from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parents[1]
workflow = YAML(typ="safe").load((ROOT / ".github/workflows/sync-repository.yml").read_text(encoding="utf-8"))
triggers = workflow.get("on", workflow.get(True, {}))
assert triggers["push"]["branches"] == ["main"]
assert workflow["jobs"]["acknowledge-push"]["if"] == "${{ github.event_name == 'push' }}"
assert workflow["jobs"]["sync"]["if"] == "${{ github.event_name != 'push' }}"

print("sync-on-setup-change regression test passed")
