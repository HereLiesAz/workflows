#!/usr/bin/env python3
"""Regression tests for one-commit central catalog synchronization."""
from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import patch

from retry_repository_sync import IdempotentGitHub, core

ROOT = Path(__file__).resolve().parents[1]


def existing_blob():
    return {
        "type": "file",
        "sha": "blob-old",
        "encoding": "base64",
        "content": base64.b64encode(b"old\n").decode(),
    }


def test_multiple_central_files_publish_as_one_git_commit():
    gh = IdempotentGitHub("test-token")
    staged_contents = {}

    def contents(_repository, path, ref=None):
        return {"sha": "blob-old"}

    with patch.object(gh, "contents", side_effect=contents):
        gh.put_file(core.CENTRAL_REPOSITORY, "registry/1/manifest.json", "manifest\n", "manifest", branch="main")
        gh._central_original_contents[("registry/1/obsolete.yml", "main")] = "obsolete\n"
        gh.json(
            "DELETE",
            f"/repos/{core.CENTRAL_REPOSITORY}/contents/registry/1/obsolete.yml",
            {"message": "remove obsolete workflow", "sha": "blob-old", "branch": "main"},
        )
        assert gh.get_file(core.CENTRAL_REPOSITORY, "registry/1/manifest.json")[0] == "manifest\n"
        try:
            gh.get_file(core.CENTRAL_REPOSITORY, "registry/1/obsolete.yml")
        except core.ApiError as exc:
            assert "-> 404:" in str(exc)
        else:
            raise AssertionError("staged deletion should read as missing")
        assert len(gh._central_pending) == 2

    calls = []

    def api(method, path, body=None):
        calls.append((method, path, body))
        if method == "GET" and path.endswith("/git/ref/heads/main"):
            return {"object": {"sha": "base-commit"}}
        if method == "GET" and path.endswith("/git/commits/base-commit"):
            return {"tree": {"sha": "base-tree"}}
        if method == "POST" and path.endswith("/git/blobs"):
            return {"sha": f"blob-{len([c for c in calls if c[1].endswith('/git/blobs')])}"}
        if method == "POST" and path.endswith("/git/trees"):
            staged_contents.update({item["path"]: item["sha"] for item in body["tree"]})
            assert any(item["path"] == "registry/1/obsolete.yml" and item["sha"] is None for item in body["tree"])
            return {"sha": "new-tree"}
        if method == "POST" and path.endswith("/git/commits"):
            assert body["parents"] == ["base-commit"]
            return {"sha": "new-commit"}
        if method == "PATCH" and path.endswith("/git/refs/heads/main"):
            assert body == {"sha": "new-commit", "force": False}
            return {"object": {"sha": "new-commit"}}
        raise AssertionError(f"unexpected GitHub API call: {method} {path}")

    with patch.object(gh, "contents", side_effect=contents), patch.object(gh, "json", side_effect=api):
        gh.flush_central_batch()

    assert set(staged_contents) == {
        "registry/1/manifest.json",
        "registry/1/obsolete.yml",
    }
    assert staged_contents["registry/1/obsolete.yml"] is None
    assert len([call for call in calls if call[0] == "POST" and call[1].endswith("/git/commits")]) == 1
    assert len([call for call in calls if call[0] == "PATCH" and call[1].endswith("/git/refs/heads/main")]) == 1
    assert not gh._central_pending


def test_identical_central_write_is_not_staged():
    gh = IdempotentGitHub("test-token")
    with patch.object(gh, "contents", return_value=existing_blob()):
        gh.put_file(core.CENTRAL_REPOSITORY, "registry/1/manifest.json", "old\n", "no-op", branch="main")
    assert not gh._central_pending


def test_worker_configuration_is_part_of_the_original_sync():
    sync_source = (ROOT / "scripts/sync_repository.py").read_text(encoding="utf-8")
    workflow_source = (ROOT / ".github/workflows/sync-repository.yml").read_text(encoding="utf-8")
    assert '_base_sync_repository(gh, repository, worker_url, dry_run)' in sync_source
    assert "Mark worker_url_configured=true" not in workflow_source
    retry_source = (ROOT / "scripts/retry_repository_sync.py").read_text(encoding="utf-8")
    assert "gh.flush_central_batch" in retry_source
    assert "sync-repository-{0}-{1}" in workflow_source
    assert "inputs.dry_run == true && 'main'" in workflow_source
    assert "fetch-depth: 0" in workflow_source
    assert 'base_sha="$(git rev-parse origin/main)"' in workflow_source
    assert "Fold repository catalog sync into one controller push" in workflow_source
    assert 'git merge --no-ff --no-edit' in workflow_source
    assert 'git push origin HEAD:main' in workflow_source



def test_sync_workflow_has_unique_steps_and_ids():
    workflow = core.load_yaml((ROOT / ".github/workflows/sync-repository.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["sync"]["steps"]
    ids = [step["id"] for step in steps if step.get("id")]
    assert len(ids) == len(set(ids)), f"duplicate step IDs: {ids}"
    names = [step.get("name") for step in steps]
    for name in (
        "Install centralizer dependency",
        "Subscribe controller workflow lifecycle events",
        "Resolve target repositories",
        "Register webhooks and sync",
    ):
        assert names.count(name) == 1, f"{name!r} appears {names.count(name)} times"
    assert len(steps) < 100, f"sync job unexpectedly has {len(steps)} steps"


def test_deleted_local_workflows_are_marked_obsolete():
    source = (ROOT / "scripts/sync_repository_catalog.py").read_text(encoding="utf-8")
    assert 'stale_entry.get("status") not in {"active", "local"}' in source


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("repository sync batch ok")
