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
        self.writes = []

    def contents(self, full_name, path, ref=None):
        self.reads += 1
        sha, value = ("old", "old content") if self.reads == 1 else self.after
        return {"type": "file", "sha": sha, "encoding": "base64", "content": base64.b64encode(value.encode()).decode()}

    def json(self, method, path, body=None):
        self.writes.append(dict(body))
        if len(self.writes) == 1:
            try:
                raise urllib.error.HTTPError("https://api.github.com" + path, 409, "Conflict", {}, None)
            except urllib.error.HTTPError as cause:
                raise core.ApiError("PUT https://api.github.com" + path + " -> 409: Conflict") from cause


with patch.object(retry.time, "sleep"):
    for after, expected_writes in [(("old", "old content"), 2), (("new", "desired"), 1)]:
        gh = RacingGitHub(after)
        gh.put_file("HereLiesAz/workflows", "a.yml", "desired", "test", branch="main")
        assert len(gh.writes) == expected_writes
        assert all(body["sha"] == "old" for body in gh.writes)

    # The race can occur before put_file begins. Its preliminary GET must
    # not silently replace the SHA of the document used to generate the payload.
    gh = RacingGitHub(("new", "concurrent registry update"))
    repo = "HereLiesAz/workflows"
    path = "registry/123/manifest.json"
    assert gh.get_file(repo, path, ref="main") == ("old content", "old")
    try:
        gh.put_file(repo, path, "desired", "test", branch="main")
    except retry.ConcurrentSyncWrite:
        assert not gh.writes
    else:
        raise AssertionError("read-modify-write lost a concurrent update")

    gh = RacingGitHub(("new", "someone else's content"))
    try:
        gh.put_file("HereLiesAz/workflows", "a.yml", "desired", "test", branch="main")
    except core.ApiError as exc:
        assert isinstance(exc, retry.ConcurrentSyncWrite)
        assert len(gh.writes) == 1, "a new blob must trigger a replan, not a stale overwrite"
    else:
        raise AssertionError("concurrent change was overwritten")

print("ok")
