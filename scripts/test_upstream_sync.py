#!/usr/bin/env python3
"""Integration tests for safe upstream merging using temporary local Git repositories."""
from __future__ import annotations

import hashlib
import subprocess
import tempfile
from pathlib import Path

from upstream_sync import SyncError, _validate_preserve_paths, synchronize


def run(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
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


def test_safe_merge_and_preservation(root: Path) -> None:
    upstream_bare = root / "upstream.git"
    target_bare = root / "target.git"
    upstream_work = root / "upstream"
    target_work = root / "target"

    run(root, "init", "--bare", str(upstream_bare))
    run(root, "clone", str(upstream_bare), str(upstream_work))
    run(upstream_work, "checkout", "-b", "16-dev")
    write(upstream_work, "src/base.txt", "base\n")
    write(upstream_work, ".github/workflows/upstream.yml", "upstream workflow v1\n")
    write(upstream_work, "version.properties", "versionName=upstream\n")
    commit(upstream_work, "upstream base")
    run(upstream_work, "push", "-u", "origin", "16-dev")

    run(root, "clone", "--bare", str(upstream_bare), str(target_bare))
    run(root, "clone", str(target_bare), str(target_work))
    run(target_work, "checkout", "16-dev")
    write(target_work, ".github/workflows/upstream.yml", "fork workflow\n")
    write(target_work, ".github/workflows/lunchheir.yml", "fork-only workflow\n")
    write(target_work, ".github/workflow-request.yml", "requested: upstream-sync\n")
    write(target_work, "version.properties", "versionName=0.3.3.7\n")
    write(target_work, ".version-state.json", '{"version":"0.3.3.7"}\n')
    target_sha = commit(target_work, "fork configuration")
    run(target_work, "push", "origin", "16-dev")

    write(upstream_work, "src/base.txt", "base plus nightly\n")
    write(upstream_work, ".github/workflows/upstream.yml", "upstream workflow v2\n")
    write(upstream_work, ".github/workflows/new-upstream.yml", "must not be imported\n")
    write(upstream_work, "version.properties", "versionName=99.99.99.99\n")
    upstream_sha = commit(upstream_work, "upstream nightly")
    run(upstream_work, "push", "origin", "16-dev")

    preserved = [".github/workflows", ".github/workflow-request.yml", "version.properties", ".version-state.json"]
    result = synchronize(
        target_work,
        upstream_url=str(upstream_bare),
        upstream_branch="16-dev",
        target_branch="16-dev",
        expected_target_sha=target_sha,
        preserve_paths=preserved,
        push=False,
    )
    assert result["status"] == "merged" and result["changed"] is True
    merge_sha = run(target_work, "rev-parse", "HEAD")
    parents = run(target_work, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert parents == [merge_sha, target_sha, upstream_sha], parents
    assert (target_work / "src/base.txt").read_text(encoding="utf-8") == "base plus nightly\n"
    assert (target_work / ".github/workflows/upstream.yml").read_text(encoding="utf-8") == "fork workflow\n"
    assert (target_work / ".github/workflows/lunchheir.yml").exists()
    assert not (target_work / ".github/workflows/new-upstream.yml").exists()
    assert (target_work / ".github/workflow-request.yml").read_text(encoding="utf-8") == "requested: upstream-sync\n"
    assert (target_work / "version.properties").read_text(encoding="utf-8") == "versionName=0.3.3.7\n"
    assert (target_work / ".version-state.json").exists()
    run(target_work, "push", "origin", "16-dev")

    noop = synchronize(
        target_work,
        upstream_url=str(upstream_bare),
        upstream_branch="16-dev",
        target_branch="16-dev",
        expected_target_sha=merge_sha,
        preserve_paths=preserved,
        push=False,
    )
    assert noop["status"] == "up-to-date" and noop["changed"] is False

    # An application-source conflict must abort without changing the target branch.
    write(target_work, "src/conflict.txt", "fork value\n")
    conflict_base = commit(target_work, "fork app change")
    run(target_work, "push", "origin", "16-dev")
    write(upstream_work, "src/conflict.txt", "upstream value\n")
    commit(upstream_work, "upstream conflicting app change")
    run(upstream_work, "push", "origin", "16-dev")
    try:
        synchronize(
            target_work,
            upstream_url=str(upstream_bare),
            upstream_branch="16-dev",
            target_branch="16-dev",
            expected_target_sha=conflict_base,
            preserve_paths=preserved,
            push=False,
        )
    except SyncError as exc:
        assert "conflicts outside fork-preserved paths" in str(exc)
    else:
        raise AssertionError("app-source conflict was not rejected")
    assert run(target_work, "rev-parse", "HEAD") == conflict_base
    assert not (target_work / ".git/MERGE_HEAD").exists()


def test_preserved_paths_are_literal() -> None:
    assert _validate_preserve_paths([".github/workflows", "version.properties"]) == [
        ".github/workflows",
        "version.properties",
    ]
    for bad in (["../outside"], ["/absolute"], ["src/**"], ["a/../b"]):
        try:
            _validate_preserve_paths(bad)
        except SyncError:
            pass
        else:
            raise AssertionError(f"unsafe preserve path accepted: {bad}")


def test_reviewed_binding() -> None:
    root = Path(__file__).resolve().parents[1]
    catalog = (root / "scripts" / "semantic_catalog.py").read_text(encoding="utf-8")

    source = root / "docs" / "reviewed-sources" / "lunchheir-upstream-sync.yml"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    expected = "9c18b4ee550bfa782109be54e56ce328da4aed3d6b1e0e2c5531d30d0299f2c2"
    assert digest == expected, f"reviewed target source hash changed: {digest}"
    assert expected in catalog, "reviewed upstream source hash is missing from semantic catalog"
    assert '"upstream_repository": "LawnchairLauncher/lawnchair"' in catalog
    assert '"upstream_branch": "16-dev"' in catalog
    assert '"target_branch": "16-dev"' in catalog
    assert '"app_name": "Lunch Heir", "prerelease": True' in catalog

    release_source = root / "docs" / "reviewed-sources" / "lunchheir-android-github-release.yml"
    release_digest = hashlib.sha256(release_source.read_bytes()).hexdigest()
    release_expected = "4e221871e3f6cbfb9946b3410bb350af49f3d43c603774cac0045f571b63f9c6"
    assert release_digest == release_expected, f"reviewed release source hash changed: {release_digest}"
    assert release_expected in catalog, "reviewed release source hash is missing from semantic catalog"
    assert f'PURPOSE_PROFILES["{release_expected}"] = PURPOSE_PROFILES["2e0dbfd3bdf85dc17d80ad765ab390f518c724cca7a4e6b5680ff91a1f384948"]' in catalog
    release_text = release_source.read_text(encoding="utf-8")
    assert '- "**"' in release_text
    assert '"!.github/workflows/**"' in release_text
    assert '"!version.properties"' in release_text

    workflow = (root / ".github" / "workflows" / "upstream-sync.yml").read_text(encoding="utf-8")
    assert "# workflow-policy: generalized-v1" in workflow
    assert "target_repository:" in workflow

def main() -> int:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        run(root, "init")
        run(root, "config", "user.name", "Test")
        run(root, "config", "user.email", "test@example.invalid")
        test_safe_merge_and_preservation(root)
    test_preserved_paths_are_literal()
    test_reviewed_binding()
    print("upstream sync integration tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
