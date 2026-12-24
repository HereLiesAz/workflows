#!/usr/bin/env python3
"""Conflict-safe synchronization of a fork branch with a configured public upstream.

The target repository is checked out at the exact event SHA. The script refuses to
push if the branch moved, if the merge has conflicts outside preserved paths, or
if the resulting merge is not a real two-parent merge. It never force-pushes.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any


class SyncError(RuntimeError):
    """A safe upstream synchronization could not be completed."""


def git(repo: Path, *args: str, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise SyncError(f"git {' '.join(args[:3])} failed: {detail}")
    return result


def _valid_ref(repo: Path, name: str, label: str) -> str:
    if not name or git(repo, "check-ref-format", "--branch", name, check=False).returncode:
        raise SyncError(f"Invalid {label}: {name!r}")
    return name


def _validate_preserve_paths(values: Any) -> list[str]:
    if not isinstance(values, list) or not values:
        raise SyncError("purpose profile preserve_paths must be a non-empty array")
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value:
            raise SyncError(f"Invalid preserved path: {value!r}")
        path = PurePosixPath(value)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise SyncError(f"Unsafe preserved path: {value!r}")
        if any(char in value for char in "*?[]\\"):
            raise SyncError(f"Preserved paths must be literal paths, not globs: {value!r}")
        normalized = path.as_posix()
        if normalized not in result:
            result.append(normalized)
    return result


def _is_preserved(path: str, preserved: list[str]) -> bool:
    return any(path == item or path.startswith(item.rstrip("/") + "/") for item in preserved)


def _remove_worktree_path(repo: Path, relative: str) -> None:
    target = repo / relative
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(target)
    elif target.exists() or target.is_symlink():
        target.unlink()


def _restore_preserved_paths(repo: Path, base_sha: str, preserved: list[str]) -> None:
    for relative in preserved:
        git(repo, "rm", "-r", "-f", "--cached", "--ignore-unmatch", "--", relative, check=False)
        _remove_worktree_path(repo, relative)
        original = git(repo, "ls-tree", "-r", "--name-only", base_sha, "--", relative).stdout.splitlines()
        if original:
            git(repo, "checkout", base_sha, "--", relative)
            git(repo, "add", "-A", "--", relative)
    git(repo, "commit", "--amend", "--no-edit")


def synchronize(
    target_dir: str | Path,
    *,
    upstream_url: str,
    upstream_branch: str,
    target_branch: str,
    expected_target_sha: str,
    preserve_paths: list[str],
    push: bool = False,
    token: str = "",
) -> dict[str, Any]:
    repo = Path(target_dir).resolve()
    if not (repo / ".git").exists():
        raise SyncError(f"Target checkout is not a Git repository: {repo}")
    if not re.fullmatch(r"[0-9a-f]{40,64}", expected_target_sha):
        raise SyncError("target SHA must be a full hexadecimal Git object ID")

    target_branch = _valid_ref(repo, target_branch, "target branch")
    upstream_branch = _valid_ref(repo, upstream_branch, "upstream branch")
    if git(repo, "rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
        raise SyncError("Target checkout is not a working tree")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    if head != expected_target_sha:
        raise SyncError(f"Checkout SHA changed: expected {expected_target_sha}, got {head}")

    # The event may have waited in the central queue. Never merge against a stale
    # target snapshot or push over a newer commit.
    git(repo, "fetch", "--no-tags", "origin", f"+refs/heads/{target_branch}:refs/remotes/origin/{target_branch}")
    remote_target = git(repo, "rev-parse", f"refs/remotes/origin/{target_branch}").stdout.strip()
    if remote_target != expected_target_sha:
        raise SyncError(
            f"Target branch moved while this sync was queued: expected {expected_target_sha}, "
            f"current {remote_target}; retry on the next scheduled run"
        )

    git(repo, "remote", "remove", "upstream", check=False)
    git(repo, "remote", "add", "upstream", upstream_url)
    git(repo, "fetch", "--no-tags", "upstream", f"+refs/heads/{upstream_branch}:refs/remotes/upstream/{upstream_branch}")
    upstream_sha = git(repo, "rev-parse", f"refs/remotes/upstream/{upstream_branch}").stdout.strip()

    if git(repo, "merge-base", "--is-ancestor", upstream_sha, expected_target_sha, check=False).returncode == 0:
        return {
            "status": "up-to-date",
            "changed": False,
            "target_sha": expected_target_sha,
            "upstream_sha": upstream_sha,
            "preserve_paths": preserve_paths,
        }
    if git(repo, "merge-base", expected_target_sha, upstream_sha, check=False).returncode:
        raise SyncError("Target and upstream have no common Git ancestor; refusing an unrelated-history merge")

    git(repo, "config", "user.name", "github-actions[bot]")
    git(repo, "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")

    merge = git(
        repo,
        "merge",
        "--no-ff",
        "--no-commit",
        "--no-edit",
        upstream_sha,
        check=False,
    )
    if merge.returncode:
        conflicts = git(repo, "diff", "--name-only", "--diff-filter=U", check=False).stdout.splitlines()
        if not conflicts:
            git(repo, "merge", "--abort", check=False)
            detail = merge.stderr.strip() or merge.stdout.strip()
            raise SyncError(f"Upstream merge failed without a resolvable conflict list: {detail}")
        blocking = [path for path in conflicts if not _is_preserved(path, preserve_paths)]
        if blocking:
            git(repo, "merge", "--abort", check=False)
            raise SyncError(
                "Upstream merge has conflicts outside fork-preserved paths; no changes were pushed:\n"
                + "\n".join(f"  - {path}" for path in blocking)
            )
        # Remove unmerged index stages in preserved paths; restore the complete
        # paths from the first parent after creating the two-parent merge commit.
        for path in conflicts:
            git(repo, "update-index", "--force-remove", "--", path, check=False)
            _remove_worktree_path(repo, path)

    git(repo, "commit", "--no-edit")
    _restore_preserved_paths(repo, expected_target_sha, preserve_paths)

    parents = git(repo, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    if len(parents) != 3 or parents[1] != expected_target_sha or parents[2] != upstream_sha:
        raise SyncError("Result is not the expected two-parent merge commit")
    if git(repo, "diff", "--quiet", expected_target_sha, "HEAD", "--", *preserve_paths, check=False).returncode:
        raise SyncError("Fork-preserved paths changed in the resulting merge; refusing to push")

    final_sha = git(repo, "rev-parse", "HEAD").stdout.strip()
    if push:
        if not token:
            raise SyncError("GH_TOKEN is required for the non-force push")
        auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env = os.environ.copy()
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {auth}"
        env["GIT_TERMINAL_PROMPT"] = "0"
        git(repo, "push", "origin", f"HEAD:refs/heads/{target_branch}", env=env)

    return {
        "status": "merged",
        "changed": True,
        "target_sha": expected_target_sha,
        "upstream_sha": upstream_sha,
        "merge_sha": final_sha,
        "preserve_paths": preserve_paths,
        "pushed": push,
    }


def _gh_json(endpoint: str) -> dict[str, Any]:
    result = subprocess.run(
        ["gh", "api", endpoint],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        env=os.environ.copy(),
    )
    if result.returncode:
        raise SyncError(f"GitHub API lookup failed for {endpoint}: {result.stderr.strip()}")
    try:
        value = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise SyncError(f"GitHub API returned invalid JSON for {endpoint}") from exc
    if not isinstance(value, dict):
        raise SyncError(f"GitHub API returned an unexpected response for {endpoint}")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely merge a configured public upstream into a fork branch.")
    parser.add_argument("--target-dir", required=True)
    args = parser.parse_args()

    profile = json.loads(os.environ.get("PROFILE_JSON") or "{}")
    if not isinstance(profile, dict):
        raise SyncError("purpose_profile_json must be a JSON object")
    target_repository = os.environ.get("TARGET_REPOSITORY", "")
    target_repository_id = os.environ.get("TARGET_REPOSITORY_ID", "")
    expected_sha = os.environ.get("TARGET_SHA", "")
    target_ref_name = os.environ.get("TARGET_REF_NAME", "")
    target_ref_type = os.environ.get("TARGET_REF_TYPE", "")
    token = os.environ.get("GH_TOKEN", "")
    upstream_repository = str(profile.get("upstream_repository") or "")
    upstream_branch = str(profile.get("upstream_branch") or "")
    target_branch = str(profile.get("target_branch") or "")

    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", target_repository):
        raise SyncError(f"Invalid target repository: {target_repository!r}")
    if not target_repository_id or not target_repository_id.isdigit():
        raise SyncError("target repository ID is missing or invalid")
    if target_ref_type != "branch" or target_ref_name != target_branch:
        raise SyncError(
            f"Refusing target ref {target_ref_type}:{target_ref_name}; profile permits only branch {target_branch}"
        )
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", upstream_repository):
        raise SyncError(f"Invalid upstream repository in purpose profile: {upstream_repository!r}")
    if upstream_repository.casefold() == target_repository.casefold():
        raise SyncError("Upstream repository and target repository must be different")
    if not token:
        raise SyncError("Missing required secret GH_TOKEN — central GitHub token used for target synchronization")

    target_meta = _gh_json(f"repos/{target_repository}")
    if str(target_meta.get("id")) != target_repository_id:
        raise SyncError("Target repository ID does not match the immutable registry identity")
    upstream_meta = _gh_json(f"repos/{upstream_repository}")
    if upstream_meta.get("private") is True:
        raise SyncError("Configured upstream repository must be public")

    preserve_paths = _validate_preserve_paths(profile.get("preserve_paths"))
    upstream_url = f"https://github.com/{upstream_repository}.git"
    result = synchronize(
        args.target_dir,
        upstream_url=upstream_url,
        upstream_branch=upstream_branch,
        target_branch=target_branch,
        expected_target_sha=expected_sha,
        preserve_paths=preserve_paths,
        push=True,
        token=token,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("## Upstream synchronization\n\n")
            handle.write(f"- Status: {result['status']}\n")
            handle.write(f"- Upstream: {upstream_repository}@{result['upstream_sha']}\n")
            handle.write(f"- Target: {target_repository}:{target_branch}\n")
            if result.get("merge_sha"):
                handle.write(f"- Merge commit: {result['merge_sha']}\n")
            handle.write(f"- Preserved paths: {', '.join(preserve_paths)}\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (SyncError, json.JSONDecodeError) as exc:
        print(f"::error::{exc}", file=sys.stderr)
        raise SystemExit(1)
