#!/usr/bin/env python3
"""Integration tests for path-aware, conflict-resilient upstream synchronization."""
from __future__ import annotations

import hashlib
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import upstream_sync
from upstream_sync import SyncError, _validate_paths, _validate_policy, synchronize


def run(cwd: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and result.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")
    return result.stdout.strip()


def write(repo: Path, name: str, value: str) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def commit(repo: Path, message: str) -> str:
    run(repo, "config", "user.name", "Test")
    run(repo, "config", "user.email", "test@example.invalid")
    run(repo, "add", "-A")
    run(repo, "commit", "-m", message)
    return run(repo, "rev-parse", "HEAD")


def pair(root: Path):
    upstream_bare = root / "upstream.git"
    target_bare = root / "target.git"
    upstream = root / "upstream"
    target = root / "target"
    run(root, "init", "--bare", str(upstream_bare))
    run(root, "clone", str(upstream_bare), str(upstream))
    run(upstream, "checkout", "-b", "16-dev")
    write(upstream, "src/shared.txt", "header\nmiddle\nfooter\n")
    write(upstream, "src/semantic.kt", "fun behavior() = \"base\"\n")
    write(upstream, ".github/workflows/release.yml", "upstream workflow\n")
    write(upstream, "upstream-owned.txt", "base upstream value\n")
    write(upstream, "append-only.log", "base\n")
    base = commit(upstream, "upstream base")
    run(upstream, "push", "-u", "origin", "16-dev")
    run(root, "clone", "--bare", str(upstream_bare), str(target_bare))
    run(root, "clone", str(target_bare), str(target))
    run(target, "checkout", "16-dev")
    write(target, "src/shared.txt", "downstream header\nmiddle\nfooter\n")
    write(target, "src/semantic.kt", "fun behavior() = \"downstream\"\n")
    write(target, ".github/workflows/release.yml", "downstream workflow\n")
    write(target, "upstream-owned.txt", "downstream value\n")
    write(target, "append-only.log", "base\ndownstream entry\n")
    write(target, "downstream-only.txt", "must survive\n")
    target_sha = commit(target, "downstream customizations")
    run(target, "push", "origin", "16-dev")
    return upstream_bare, upstream, target_bare, target, base, target_sha


def policy():
    return {
        "preserve_paths": [".github/workflows", "downstream-only.txt"],
        "upstream_paths": ["upstream-owned.txt"],
        "append_only_paths": ["append-only.log"],
    }


def test_three_way_policy_merge_and_idempotency(root: Path) -> None:
    upstream_bare, upstream, target_bare, target, base, target_sha = pair(root)
    # Independent edits to the same source file are combined by Git's real 3-way merge.
    write(upstream, "src/shared.txt", "header\nmiddle\nupstream footer\n")
    # Both branches append to the explicitly declared append-only file.
    write(upstream, "append-only.log", "base\nupstream entry\n")
    # An upstream-owned path intentionally conflicts and must take upstream.
    write(upstream, "upstream-owned.txt", "upstream wins\n")
    upstream_sha = commit(upstream, "upstream changes")
    run(upstream, "push", "origin", "16-dev")

    result = synchronize(
        target, upstream_url=str(upstream_bare), upstream_branch="16-dev",
        target_branch="16-dev", expected_target_sha=target_sha,
        push=False, **policy(),
    )
    assert result["status"] == "merged" and result["changed"] is True
    merge_sha = run(target, "rev-parse", "HEAD")
    assert run(target, "rev-list", "--parents", "-n", "1", "HEAD").split() == [
        merge_sha, target_sha, upstream_sha,
    ]
    assert run(target, "merge-base", target_sha, upstream_sha) == base
    assert (target / "src/shared.txt").read_text() == "downstream header\nmiddle\nupstream footer\n"
    assert (target / ".github/workflows/release.yml").read_text() == "downstream workflow\n"
    assert (target / "downstream-only.txt").read_text() == "must survive\n"
    assert (target / "upstream-owned.txt").read_text() == "upstream wins\n"
    assert (target / "append-only.log").read_text() == "base\ndownstream entry\nupstream entry\n"

    run(target, "push", "origin", "16-dev")
    noop = synchronize(
        target, upstream_url=str(upstream_bare), upstream_branch="16-dev",
        target_branch="16-dev", expected_target_sha=merge_sha,
        push=False, **policy(),
    )
    assert noop["status"] == "up-to-date" and noop["changed"] is False
    assert run(target, "rev-parse", "HEAD") == merge_sha


def test_semantic_conflict_aborts_without_push_and_can_retry(root: Path) -> None:
    upstream_bare, upstream, target_bare, target, _, target_sha = pair(root)
    write(upstream, "src/semantic.kt", "fun behavior() = \"upstream\"\n")
    upstream_sha = commit(upstream, "upstream semantic change")
    run(upstream, "push", "origin", "16-dev")
    try:
        synchronize(
            target, upstream_url=str(upstream_bare), upstream_branch="16-dev",
            target_branch="16-dev", expected_target_sha=target_sha,
            push=True, token="test-token", **policy(),
        )
    except SyncError as exc:
        assert "Unresolved semantic conflicts" in str(exc)
        assert "src/semantic.kt" in str(exc)
    else:
        raise AssertionError("behavioral conflict was silently resolved")
    assert run(target, "rev-parse", "HEAD") == target_sha
    assert run(target_bare, "rev-parse", "refs/heads/16-dev") == target_sha
    assert run(target, "rev-parse", "--verify", "MERGE_HEAD", check=False) == ""

    # The exact same upstream update can be retried after an explicit safe policy is added.
    retry_policy = policy()
    retry_policy["upstream_paths"].append("src/semantic.kt")
    result = synchronize(
        target, upstream_url=str(upstream_bare), upstream_branch="16-dev",
        target_branch="16-dev", expected_target_sha=target_sha,
        push=False, **retry_policy,
    )
    assert result["status"] == "merged"
    assert (target / "src/semantic.kt").read_text() == 'fun behavior() = "upstream"\n'
    assert (target / "upstream-owned.txt").read_text() == "base upstream value\n"
    assert run(target, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:] == [target_sha, upstream_sha]


def test_stale_event_refreshes_to_current_fast_forward_head(root: Path) -> None:
    upstream_bare, upstream, _, target, _, stale_sha = pair(root)
    write(target, "local.txt", "newer downstream commit\n")
    current_sha = commit(target, "new target commit")
    run(target, "push", "origin", "16-dev")
    write(upstream, "src/new-upstream.txt", "upstream change after queued event\n")
    upstream_sha = commit(upstream, "new upstream commit")
    run(upstream, "push", "origin", "16-dev")
    # The workflow checkout is pinned to the older event SHA while origin has advanced.
    run(target, "reset", "--hard", stale_sha)

    result = synchronize(
        target, upstream_url=str(upstream_bare), upstream_branch="16-dev",
        target_branch="16-dev", expected_target_sha=stale_sha,
        push=False, **policy(),
    )
    assert result["status"] == "merged"
    parents = run(target, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert parents[1:] == [current_sha, upstream_sha]
    assert (target / "local.txt").read_text() == "newer downstream commit\n"
    assert (target / "src/new-upstream.txt").read_text() == "upstream change after queued event\n"



def test_directory_rename_keeps_downstream_additions_in_original_package_path(root: Path) -> None:
    upstream_bare = root / "rename-upstream.git"
    target_bare = root / "rename-target.git"
    upstream = root / "rename-upstream"
    target = root / "rename-target"
    run(root, "init", "--bare", str(upstream_bare))
    run(root, "clone", str(upstream_bare), str(upstream))
    run(upstream, "checkout", "-b", "16-dev")
    for name in ("FolderA.kt", "FolderB.kt", "FolderC.kt"):
        write(upstream, f"lawnchair/src/app/lawnchair/folder/{name}", f"package app.lawnchair.folder\\nclass {name[:-3]}\\n")
    base = commit(upstream, "upstream folder base")
    run(upstream, "push", "-u", "origin", "16-dev")
    run(root, "clone", "--bare", str(upstream_bare), str(target_bare))
    run(root, "clone", str(target_bare), str(target))
    run(target, "checkout", "16-dev")
    write(target, "lawnchair/src/app/lawnchair/folder/DownstreamOnly.kt", "package app.lawnchair.folder\\nclass DownstreamOnly\\n")
    write(target, "downstream-marker.txt", "must survive\\n")
    target_sha = commit(target, "downstream adds folder feature")
    run(target, "push", "origin", "16-dev")
    (upstream / "lawnchair/src/app/lawnchair/gestures/folder").mkdir(parents=True, exist_ok=True)
    for name in ("FolderA.kt", "FolderB.kt", "FolderC.kt"):
        run(upstream, "mv", f"lawnchair/src/app/lawnchair/folder/{name}", f"lawnchair/src/app/lawnchair/gestures/folder/{name}")
    upstream_sha = commit(upstream, "upstream moves folder gesture sources")
    run(upstream, "push", "origin", "16-dev")

    result = synchronize(
        target, upstream_url=str(upstream_bare), upstream_branch="16-dev",
        target_branch="16-dev", expected_target_sha=target_sha,
        preserve_paths=["downstream-marker.txt"],
        disable_directory_renames=True, push=False,
    )
    assert result["status"] == "merged"
    assert result["directory_renames_disabled"] is True
    assert run(target, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:] == [target_sha, upstream_sha]
    assert (target / "lawnchair/src/app/lawnchair/folder/DownstreamOnly.kt").exists()
    assert not (target / "lawnchair/src/app/lawnchair/gestures/folder/DownstreamOnly.kt").exists()
    assert (target / "lawnchair/src/app/lawnchair/gestures/folder/FolderA.kt").exists()
    assert (target / "downstream-marker.txt").read_text() == "must survive\\n"

def test_policy_paths_are_literal_and_non_overlapping() -> None:
    assert _validate_paths([".github/workflows", "version.properties"], "preserve_paths") == [
        ".github/workflows", "version.properties",
    ]
    for bad in (["../outside"], ["/absolute"], ["src/**"], ["a/../b"]):
        try:
            _validate_paths(bad, "preserve_paths")
        except SyncError:
            pass
        else:
            raise AssertionError(f"unsafe preserved path accepted: {bad}")
    try:
        _validate_policy({
            "preserve_paths": ["src/custom"],
            "upstream_paths": ["src/custom/file.kt"],
        })
    except SyncError as exc:
        assert "overlaps" in str(exc)
    else:
        raise AssertionError("overlapping path ownership was accepted")


def test_lunchheir_profile_and_reviewed_binding() -> None:
    root = Path(__file__).resolve().parents[1]
    catalog = (root / "scripts" / "semantic_catalog.py").read_text(encoding="utf-8")
    source = root / "docs" / "reviewed-sources" / "lunchheir-upstream-sync.yml"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    expected = "3aef79ff141cf954965c5a5a548b7d6ae49cf2876438c3e206d5074496dda2e6"
    assert digest == expected, f"reviewed target source hash changed: {digest}"
    assert expected in catalog
    reviewed_source = source.read_text(encoding="utf-8")
    assert '  push:\n' in reviewed_source
    assert '.github/workflows/upstream-sync.yml' in reviewed_source
    assert '"upstream_repository": "LawnchairLauncher/lawnchair"' in catalog
    assert '"upstream_branch": "16-dev"' in catalog
    assert '"target_branch": "16-dev"' in catalog
    assert '"disable_directory_renames": True' in catalog
    for protected in (
        '".github/workflows"', '".github/workflow-request.yml"',
        '"version.properties"', '".version-state.json"', '"branding"', '"README.md"',
        '"lawnchair/src/app/lawnchair/LawnchairApp.kt"',
        '"src/com/android/launcher3/model/ModelDbController.java"',
        '"src/com/android/launcher3/model/PackageUpdatedTask.java"',
        '"lawnchair/src/app/lawnchair/backup/DailyBackupManager.kt"',
        '"lawnchair/src/app/lawnchair/backup/DailyBackupWorker.kt"',
        '"lawnchair/src/app/lawnchair/backup/SharedPrefsXml.kt"',
        '"lawnchair/src/app/lawnchair/folder/FolderNesting.kt"',
        '"lawnchair/src/app/lawnchair/folder/GroupPlacement.kt"',
        '"lawnchair/src/app/lawnchair/folder/GroupPromotion.kt"',
        '"lawnchair/src/app/lawnchair/folder/GroupView.kt"',
        '"lawnchair/src/app/lawnchair/folder/SmartFolderFiller.kt"',
        '"lawnchair/src/app/lawnchair/folder/SmartRule.kt"',
        '"lawnchair/src/app/lawnchair/folder/SmartRuleDialog.kt"',
        '"docs/lunchheir"',
    ):
        assert protected in catalog, f"Lunch Heir downstream customization is not protected: {protected}"

    release_source = root / "docs" / "reviewed-sources" / "lunchheir-android-github-release.yml"
    release_digest = hashlib.sha256(release_source.read_bytes()).hexdigest()
    release_expected = "4e221871e3f6cbfb9946b3410bb350af49f3d43c603774cac0045f571b63f9c6"
    assert release_digest == release_expected
    assert release_expected in catalog
    workflow = (root / ".github" / "workflows" / "upstream-sync.yml").read_text(encoding="utf-8")
    assert "# workflow-policy: generalized-v1" in workflow
    assert "target_repository:" in workflow


def main() -> int:
    for test in (
        test_three_way_policy_merge_and_idempotency,
        test_semantic_conflict_aborts_without_push_and_can_retry,
        test_stale_event_refreshes_to_current_fast_forward_head,
        test_directory_rename_keeps_downstream_additions_in_original_package_path,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run(root, "init")
            test(root)
    test_policy_paths_are_literal_and_non_overlapping()
    test_lunchheir_profile_and_reviewed_binding()
    print("upstream sync integration tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
