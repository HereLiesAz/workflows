#!/usr/bin/env python3
"""A blob write the token may not make names the missing permission instead of a bare 404."""
from __future__ import annotations

import base64
import urllib.error
from unittest.mock import patch

import retry_repository_sync as retry
import sync_repository as sync
import sync_repository_catalog as core


class DeniedGitHub:
    """Reads succeed (the token can read the repository); only the blob write is refused."""

    def __init__(self, status: int) -> None:
        self.status = status

    def get_file(self, repository: str, path: str, ref: str | None = None):
        raise core.ApiError(f"GET https://api.github.com/repos/{repository}/contents/{path} -> 404: Not Found")

    def json(self, method: str, path: str, body=None):
        if method == "GET" and "/git/ref/" in path:
            return {"object": {"sha": "abc"}}
        if method == "GET" and "/git/commits/" in path:
            return {"tree": {"sha": "tree"}}
        raise core.ApiError(f"{method} https://api.github.com{path} -> {self.status}: Not Found")


for status in (404, 403):
    try:
        sync._commit_staged_target_files(
            DeniedGitHub(status),
            "HereLiesAz/example",
            "main",
            {"a.yml": ("x: 1\n", "add a.yml")},
            expected_head="abc",
        )
    except RuntimeError as exc:
        assert "GH_TOKEN cannot write to HereLiesAz/example" in str(exc), exc
        assert "Contents: write" in str(exc), exc
    else:
        raise AssertionError(f"no error for {status}")

# A conflict can be the result of another file's commit to the same branch;
# a changed blob, however, must never be overwritten with an old payload.
class RacingGitHub(retry.IdempotentGitHub):
    def __init__(self, after):
        super().__init__("test")
        self.central_sync_branch = ""
        self.after = after
        self.reads = 0
        self.calls = []

    def contents(self, full_name, path, ref=None):
        self.reads += 1
        sha, value = ("old", "old content") if self.reads == 1 else self.after
        return {"type": "file", "sha": sha, "encoding": "base64", "content": base64.b64encode(value.encode()).decode()}

    def json(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path.endswith("/git/ref/heads/main"):
            return {"object": {"sha": "base"}}
        if method == "GET" and path.endswith("/git/commits/base"):
            return {"tree": {"sha": "tree"}}
        if method == "POST" and path.endswith("/git/blobs"):
            return {"sha": "new-blob"}
        if method == "POST" and path.endswith("/git/trees"):
            return {"sha": "new-tree"}
        if method == "POST" and path.endswith("/git/commits"):
            return {"sha": "new-commit"}
        if method == "PATCH" and path.endswith("/git/refs/heads/main"):
            return {"object": {"sha": "new-commit"}}
        raise AssertionError(f"unexpected GitHub API call: {method} {path}")


# A batch publishes when the original blob is still current.
gh = RacingGitHub(("old", "old content"))
gh.put_file("HereLiesAz/workflows", "a.yml", "desired", "test", branch="main")
assert len(gh._central_pending) == 1
gh.flush_central_batch()
assert len([call for call in gh.calls if call[0] == "POST" and call[1].endswith("/git/blobs")]) == 1
assert len([call for call in gh.calls if call[0] == "PATCH"]) == 1

# If the blob changes after staging, the batch aborts before creating any blobs.
gh = RacingGitHub(("new", "desired"))
gh.put_file("HereLiesAz/workflows", "a.yml", "desired", "test", branch="main")
try:
    gh.flush_central_batch()
except retry.ConcurrentSyncWrite:
    assert not [call for call in gh.calls if call[0] in {"POST", "PATCH"}]
else:
    raise AssertionError("central batch overwrote a concurrent change")

# A retry sees the desired content already present and becomes a no-op.
gh.put_file("HereLiesAz/workflows", "a.yml", "desired", "test", branch="main")
assert not gh._central_pending

# A race between the reconciliation read and staging is rejected immediately.
gh = RacingGitHub(("new", "someone else's content"))
repo = "HereLiesAz/workflows"
path = "registry/123/manifest.json"
assert gh.get_file(repo, path, ref="main") == ("old content", "old")
try:
    gh.put_file(repo, path, "desired", "test", branch="main")
except retry.ConcurrentSyncWrite:
    assert not gh._central_pending
else:
    raise AssertionError("read-modify-write lost a concurrent update")

print("ok")
