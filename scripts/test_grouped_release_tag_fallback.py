#!/usr/bin/env python3
"""Exercise the real grouped-tag publisher with mocked Git and GitHub calls."""
from __future__ import annotations

import ast
import json
import re
import subprocess
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / ".github/actions/minor-grouped-release/publish.py"
source_tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
declaration = next(node for node in source_tree.body
                   if isinstance(node, ast.FunctionDef) and node.name == "ensure_group_tag")
source_code = compile(ast.Module(body=[declaration], type_ignores=[]), str(SOURCE), "exec")
TAG_SHA = "a" * 40
COMMIT_SHA = "b" * 40


def scenario(*, push_success=False, remote_exists=False, api_ref_conflict=False,
             api_tag_failure=False, prefix_only=False):
    calls = []
    remote = [remote_exists]

    def fake_git(*args):
        calls.append(("git", *args))
        assert args == (
            "tag", "-a", "0.12.35", COMMIT_SHA, "-m", "illumera 0.12.35 grouped release"
        )

    def fake_gh(*args, capture=False):
        calls.append(("gh", *args))
        if "git/tags" in args[3]:
            if api_tag_failure:
                raise subprocess.CalledProcessError(422, args)
            return json.dumps({"sha": TAG_SHA})
        assert args[3] == "repos/HereLiesAz/illumera/git/refs"
        assert args[-2:] == ("-f", "sha=" + TAG_SHA)
        if api_ref_conflict:
            remote[0] = True
            raise subprocess.CalledProcessError(422, args)
        remote[0] = True
        return ""

    class FakeProcess:
        PIPE = subprocess.PIPE
        CalledProcessError = subprocess.CalledProcessError

        @staticmethod
        def run(args, **kwargs):
            calls.append(("run", *args))
            if args[0] == "git":
                assert args == ["git", "push", "origin", "refs/tags/0.12.35"]
                return subprocess.CompletedProcess(args, 0 if push_success else 1,
                                                   "", "" if push_success else "(failed)")
            assert args == [
                "gh", "api", "repos/HereLiesAz/illumera/git/ref/tags/0.12.35"
            ]
            if prefix_only:
                return subprocess.CompletedProcess(args, 0,
                                                   '[{"ref":"refs/tags/0.12.35.1"}]', "")
            if remote[0]:
                return subprocess.CompletedProcess(args, 0,
                                                   '{"ref":"refs/tags/0.12.35"}', "")
            return subprocess.CompletedProcess(args, 1, "", "HTTP 404")

    def fake_fail(message):
        calls.append(("fail", message))
        raise SystemExit(message)

    globals_ = {
        "group_tag": "0.12.35",
        "group_title": "illumera 0.12.35",
        "target_sha": COMMIT_SHA,
        "repo": "HereLiesAz/illumera",
        "tag_target": lambda tag: None,
        "git": fake_git,
        "gh": fake_gh,
        "subprocess": FakeProcess,
        "git_auth_env": lambda: {},
        "json": json,
        "re": re,
        "fail": fake_fail,
    }
    exec(source_code, globals_)
    try:
        globals_["ensure_group_tag"]()
        return calls, None
    except SystemExit as exc:
        return calls, str(exc)


calls, failure = scenario(push_success=True)
assert failure is None
assert not any(call[0] == "gh" for call in calls)

calls, failure = scenario()
assert failure is None
assert ("gh", "api", "--method", "POST", "repos/HereLiesAz/illumera/git/tags",
        "-f", "tag=0.12.35", "-f", "message=illumera 0.12.35 grouped release",
        "-f", "object=" + COMMIT_SHA, "-f", "type=commit") in calls
assert ("gh", "api", "--method", "POST", "repos/HereLiesAz/illumera/git/refs",
        "-f", "ref=refs/tags/0.12.35", "-f", "sha=" + TAG_SHA) in calls

calls, failure = scenario(remote_exists=True)
assert failure is None
assert not any(call[0] == "gh" for call in calls)

calls, failure = scenario(prefix_only=True)
assert failure is None
assert any(call[0] == "gh" for call in calls)  # Prefix-only ref cannot pass as exact.

calls, failure = scenario(api_ref_conflict=True)
assert failure is None  # Concurrent publisher created exact tag during REST creation.

calls, failure = scenario(api_tag_failure=True)
assert "Could not create grouped tag 0.12.35" in failure
assert not any(call[:4] == ("gh", "api", "--method", "POST") and
               "git/refs" in call[4] for call in calls)

print("Grouped release ref fallback: six independent scenarios passed.")


def load(*names, **globals_):
    """Compile the named top-level functions of the real publisher into a namespace."""
    body = [node for node in source_tree.body
            if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in body} == set(names)
    namespace = {"re": re, "json": json, "subprocess": subprocess, "Path": Path, **globals_}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(SOURCE), "exec"), namespace)
    return namespace


def raising_fail(message):
    raise SystemExit(message)


# A build version must appear as a whole version, never inside a longer one.
naming = load("contains_version", "name_with_version")
contains_version = naming["contains_version"]
assert contains_version("app-1.2.3.4.apk", "1.2.3.4")
assert contains_version("app-v1.2.3.4", "1.2.3.4")
assert contains_version("1.2.3.4", "1.2.3.4")
assert not contains_version("app-1.2.3.40.apk", "1.2.3.4")
assert not contains_version("app-11.2.3.4.apk", "1.2.3.4")
assert not contains_version("app-0.1.2.3.4.apk", "1.2.3.4")
assert not contains_version("app-1.2.3.4.1.apk", "1.2.3.4")
assert naming["name_with_version"]("app-1.2.3.40.apk", "1.2.3.4") == "app-1.2.3.40-1.2.3.4.apk"

# Release flags are always explicit, and a prerelease is never asked to be Latest.
for prerelease, make_latest, expected in (
    (True, True, ["--prerelease=true", "--latest=false"]),
    (False, True, ["--prerelease=false", "--latest=true"]),
    (False, False, ["--prerelease=false", "--latest=false"]),
):
    flags = load("release_flags", prerelease=prerelease,
                 mark_latest=make_latest and not prerelease)["release_flags"]()
    assert flags == expected, (prerelease, make_latest, flags)
assert "mark_latest = make_latest and not prerelease" in SOURCE.read_text(encoding="utf-8")


# Only a 404 means "no release"; any other lookup failure stops the publisher.
def lookup(returncode, stderr):
    class Process:
        PIPE = subprocess.PIPE

        @staticmethod
        def run(args, **kwargs):
            if "/releases?" in args[2]:  # the draft listing behind a 404: no drafts
                return subprocess.CompletedProcess(args, 0, "[]", "")
            return subprocess.CompletedProcess(args, returncode, '{"assets": []}', stderr)

    namespace = load("release_json", "draft_release_json", repo="HereLiesAz/illumera", fail=raising_fail)
    namespace["subprocess"] = Process
    try:
        return namespace["release_json"]("0.12.35"), None
    except SystemExit as exc:
        return None, str(exc)


assert lookup(0, "") == ({"assets": []}, None)
assert lookup(1, "gh: Not Found (HTTP 404)") == (None, None)
release, failure = lookup(1, "gh: API rate limit exceeded (HTTP 403)")
assert release is None and "Could not look up the release for tag 0.12.35" in failure


# A rerun of an older build leaves a newer build's title and notes alone.
def superseded(tags, build="0.12.35.2"):
    return load(
        "version_key", "newer_build_published",
        tag_prefix="", group_version="0.12.35", group_level="patch", build_version=build,
        git=lambda *args, capture=False: "\n".join(tags),
    )["newer_build_published"]()


assert superseded(["0.12.35.1", "0.12.35.2", "0.12.35.3"])
assert not superseded(["0.12.35.1", "0.12.35.2"])
assert not superseded(["0.12.35.2", "0.12.35.10.1"], build="0.12.35.10")


# A new group release is created with this build's assets, and a release that a
# concurrent publisher created first is joined rather than failing the build.
def create(race):
    calls = []
    state = {"exists": False}

    def fake_gh(*args, capture=False):
        calls.append(args)
        if args[:2] == ("release", "create"):
            if race:
                state["exists"] = True
                raise subprocess.CalledProcessError(1, args)
            state["exists"] = True
        return ""

    namespace = load(
        "ensure_group_release", "release_flags", "edit_release", "newer_build_published",
        "version_key",
        group_tag="0.12.35", group_title="illumera 0.12.35", group_version="0.12.35",
        group_level="patch", build_version="0.12.35.2", tag_prefix="", repo="HereLiesAz/illumera",
        prerelease=False, mark_latest=True, assets=[Path("illumera-0.12.35.2.apk")],
        gh=fake_gh, git=lambda *args, capture=False: "0.12.35.2",
        release_json=lambda tag: {"assets": []} if state["exists"] else None,
    )
    namespace["ensure_group_release"](Path("notes.md"))
    return calls


calls = create(race=False)
assert len(calls) == 1 and calls[0][:2] == ("release", "create")
assert calls[0][-3:] == ("--prerelease=false", "--latest=true", "illumera-0.12.35.2.apk")
calls = create(race=True)
assert [call[:2] for call in calls] == [("release", "create"), ("release", "edit")]

print("Grouped release publisher: naming, flags, lookup, rerun and creation scenarios passed.")


# ensure_immutable_tag: when the push, the remote lookup and the API creation are all refused, the
# publisher continues without the build tag, and the local tag it made is deleted so write_notes()
# (which lists local tags) does not advertise a tag the remote never received.
immutable = next(node for node in source_tree.body
                 if isinstance(node, ast.FunctionDef) and node.name == "ensure_immutable_tag")
immutable_code = compile(ast.Module(body=[immutable], type_ignores=[]), str(SOURCE), "exec")


def immutable_scenario(*, push_success=False):
    calls = []

    def fake_gh(*args, capture=False):
        calls.append(("gh", *args))
        raise subprocess.CalledProcessError(403, args)

    class FakeProcess:
        PIPE = subprocess.PIPE
        CalledProcessError = subprocess.CalledProcessError

        @staticmethod
        def run(args, **kwargs):
            calls.append(("run", *args))
            if args[0] == "git":
                return subprocess.CompletedProcess(args, 0 if push_success else 1, "", "refused")
            return subprocess.CompletedProcess(args, 1, "", "HTTP 404")

    globals_ = {
        "repo": "HereLiesAz/illumera",
        "tag_target": lambda tag: None,
        "git": lambda *args, **kwargs: calls.append(("git", *args)),
        "git_auth_env": lambda: {},
        "gh": fake_gh,
        "subprocess": FakeProcess,
        "json": json,
        "re": re,
        "fail": lambda message: (_ for _ in ()).throw(SystemExit(message)),
    }
    exec(immutable_code, globals_)
    globals_["ensure_immutable_tag"]("0.12.35.4", COMMIT_SHA, "build 0.12.35.4")
    return calls


calls = immutable_scenario()
assert ("git", "tag", "-a", "0.12.35.4", COMMIT_SHA, "-m", "build 0.12.35.4") in calls
assert calls[-1] == ("git", "tag", "-d", "0.12.35.4"), calls
calls = immutable_scenario(push_success=True)
assert ("git", "tag", "-d", "0.12.35.4") not in calls
print("Immutable build tag: an unpublished local tag is removed.")


# An immutable group release refuses a build that would add to it, before anything is written.
def immutable_refusal(release, published, legacy=()):
    namespace = load(
        "refuse_immutable_additions",
        group_tag="0.12.35",
        assets=[Path("app-0.12.35.4.apk")],
        migrate_legacy=bool(legacy),
        release_json=lambda tag: release,
        already_published=lambda tag, asset: published,
        legacy_release_tags=lambda: list(legacy),
        fail=raising_fail,
    )
    try:
        namespace["refuse_immutable_additions"]()
        return None
    except SystemExit as exc:
        return str(exc)


assert immutable_refusal(None, False) is None
assert immutable_refusal({"immutable": False, "assets": []}, False) is None
assert immutable_refusal({"immutable": True, "assets": []}, True) is None
refusal = immutable_refusal({"immutable": True, "assets": []}, False)
assert refusal and "Immutable releases" in refusal and "app-0.12.35.4.apk" in refusal, refusal
refusal = immutable_refusal({"immutable": True, "assets": []}, True, legacy=["0.12.35.1"])
assert refusal and "legacy" in refusal, refusal
source_text = SOURCE.read_text(encoding="utf-8")
assert source_text.index("\nrefuse_immutable_additions()") < source_text.index("\nensure_immutable_tag(build_tag")
print("Immutable group release: additions are refused before any tag or upload.")


# GitHub stores "Infinite Prompts-0.1.2.1-release.apk" as "Infinite.Prompts-0.1.2.1-release.apk". A second
# upload of the same file must be recognised as already published, not fail with "already exists".
import hashlib
import tempfile

assets = load("github_asset_name")
assert assets["github_asset_name"]("Infinite Prompts-0.1.2.1-release.apk") == "Infinite.Prompts-0.1.2.1-release.apk"
assert assets["github_asset_name"]("plain-1.0.0.1.apk") == "plain-1.0.0.1.apk"

with tempfile.TemporaryDirectory() as tmp:
    local = Path(tmp) / "Infinite Prompts-0.1.2.1-release.apk"
    local.write_bytes(b"apk bytes")
    digest = "sha256:" + hashlib.sha256(b"apk bytes").hexdigest()

    def published(remote_name, remote_digest):
        release = {"assets": [{"name": remote_name, "digest": remote_digest}]}
        ns = load("github_asset_name", "existing_asset", "already_published",
                  release_json=lambda tag: release, sha256=lambda p: hashlib.sha256(p.read_bytes()).hexdigest(),
                  fail=raising_fail, repo="o/r", gh=lambda *a, **k: "")
        return ns["already_published"]("0.1.2", local)

    assert published("Infinite.Prompts-0.1.2.1-release.apk", digest) is True  # dotted name, same bytes
    assert published("Infinite Prompts-0.1.2.1-release.apk", digest) is True  # literal name still matches
    try:
        published("Infinite.Prompts-0.1.2.1-release.apk", "sha256:" + "0" * 64)
    except SystemExit as exc:
        assert "different bytes" in str(exc)
    else:
        raise AssertionError("different bytes under the normalised name must still be refused")

print("Grouped release asset names with spaces: matched through GitHub's normalisation.")
