#!/usr/bin/env python3
"""Three-way synchronization of a fork branch with a configured public upstream.

Git performs the normal three-way merge first. Explicit path policy is applied only
to unresolved conflicts: downstream-owned paths are restored from the target parent,
upstream-owned paths accept the upstream parent, append-only paths use a narrowly
validated additive resolver, and every other semantic conflict aborts. Pushes are
non-force and occur only after merge-parent and preservation verification.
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
        ["git", *args], cwd=repo, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, env=env, check=False,
    )
    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise SyncError(f"git {' '.join(args[:3])} failed: {detail}")
    return result


def _valid_ref(repo: Path, name: str, label: str) -> str:
    if not name or git(repo, "check-ref-format", "--branch", name, check=False).returncode:
        raise SyncError(f"Invalid {label}: {name!r}")
    return name


def _validate_paths(values: Any, label: str, *, required: bool = False) -> list[str]:
    if values is None and not required:
        return []
    if not isinstance(values, list) or (required and not values):
        raise SyncError(f"purpose profile {label} must be " + ("a non-empty" if required else "an") + " array")
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value:
            raise SyncError(f"Invalid {label} entry: {value!r}")
        path = PurePosixPath(value)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise SyncError(f"Unsafe {label} entry: {value!r}")
        if any(char in value for char in "*?[]\\"):
            raise SyncError(f"{label} entries must be literal paths, not globs: {value!r}")
        normalized = path.as_posix()
        if normalized not in result:
            result.append(normalized)
    return result


def _validate_policy(profile: dict[str, Any]) -> dict[str, list[str]]:
    policy = {
        "downstream": _validate_paths(profile.get("preserve_paths"), "preserve_paths", required=True),
        "upstream": _validate_paths(profile.get("upstream_paths"), "upstream_paths"),
        "append_only": _validate_paths(profile.get("append_only_paths"), "append_only_paths"),
    }
    names = list(policy)
    for index, left_name in enumerate(names):
        for right_name in names[index + 1:]:
            for left in policy[left_name]:
                for right in policy[right_name]:
                    if left == right or left.startswith(right.rstrip("/") + "/") or right.startswith(left.rstrip("/") + "/"):
                        raise SyncError(
                            f"Conflicting path policy: {left!r} ({left_name}) overlaps "
                            f"{right!r} ({right_name})"
                        )
    return policy


def _matches(path: str, paths: list[str]) -> bool:
    return any(path == item or path.startswith(item.rstrip("/") + "/") for item in paths)


def _remove_worktree_path(repo: Path, relative: str) -> None:
    target = repo / relative
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(target)
    elif target.exists() or target.is_symlink():
        target.unlink()


def _restore_downstream_paths(repo: Path, base_sha: str, paths: list[str]) -> None:
    """Restore complete downstream-owned paths before creating the merge commit."""
    for relative in paths:
        git(repo, "rm", "-r", "-f", "--cached", "--ignore-unmatch", "--", relative, check=False)
        _remove_worktree_path(repo, relative)
        original = git(repo, "ls-tree", "-r", "--name-only", base_sha, "--", relative).stdout.splitlines()
        if original:
            git(repo, "checkout", base_sha, "--", relative)
            git(repo, "add", "-A", "--", relative)


def _restore_upstream_paths(repo: Path, upstream_sha: str, paths: list[str]) -> None:
    """Restore complete upstream-owned paths, including paths without a text conflict."""
    for relative in paths:
        git(repo, "rm", "-r", "-f", "--cached", "--ignore-unmatch", "--", relative, check=False)
        _remove_worktree_path(repo, relative)
        original = git(repo, "ls-tree", "-r", "--name-only", upstream_sha, "--", relative).stdout.splitlines()
        if original:
            git(repo, "checkout", upstream_sha, "--", relative)
            git(repo, "add", "-A", "--", relative)


def _show(repo: Path, revision: str, path: str) -> str | None:
    result = git(repo, "show", f"{revision}:{path}", check=False)
    return result.stdout if result.returncode == 0 else None


def _resolve_append_only(repo: Path, path: str, base_sha: str, upstream_sha: str) -> bool:
    """Combine independent append-only additions; reject edits, duplicates and binaries."""
    try:
        base = _show(repo, base_sha, path)
        ours = _show(repo, "HEAD", path)
        theirs = _show(repo, upstream_sha, path)
    except UnicodeDecodeError:
        return False
    if base is None or ours is None or theirs is None:
        return False
    if not ours.startswith(base) or not theirs.startswith(base):
        return False
    ours_add = ours[len(base):]
    theirs_add = theirs[len(base):]
    if ours_add == theirs_add:
        combined = ours
    else:
        if not ours_add or not theirs_add:
            return False
        ours_lines = ours_add.splitlines()
        theirs_lines = theirs_add.splitlines()
        if len(set(ours_lines)) != len(ours_lines) or len(set(theirs_lines)) != len(theirs_lines):
            return False
        if set(ours_lines) & set(theirs_lines):
            return False
        separator = "" if not base or base.endswith("\n") else "\n"
        if not ours_add.endswith("\n"):
            ours_add += "\n"
        if not theirs_add.endswith("\n"):
            theirs_add += "\n"
        combined = base + separator + ours_add + theirs_add
    target = repo / path
    if target.is_symlink() or not target.parent.resolve().is_relative_to(repo):
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(combined, encoding="utf-8")
    git(repo, "add", "--", path)
    return True


def _resolve_conflicts(
    repo: Path, conflicts: list[str], *, base_sha: str, upstream_sha: str,
    policy: dict[str, list[str]],
) -> list[str]:
    unresolved: list[str] = []
    for path in conflicts:
        if _matches(path, policy["downstream"]):
            # The full path is restored below, not merely the conflicted file.
            continue
        if _matches(path, policy["upstream"]):
            if _show(repo, upstream_sha, path) is None:
                git(repo, "rm", "-f", "--", path)
            else:
                git(repo, "checkout", "--theirs", "--", path)
                git(repo, "add", "--", path)
            continue
        if _matches(path, policy["append_only"]) and _resolve_append_only(repo, path, base_sha, upstream_sha):
            continue
        unresolved.append(path)
    return unresolved


def synchronize(
    target_dir: str | Path, *, upstream_url: str, upstream_branch: str,
    target_branch: str, expected_target_sha: str, preserve_paths: list[str],
    upstream_paths: list[str] | None = None, append_only_paths: list[str] | None = None,
    disable_directory_renames: bool = False, push: bool = False, token: str = "",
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
    if git(repo, "status", "--porcelain").stdout.strip():
        raise SyncError("Target checkout is not clean; refusing to merge over local changes")
    if git(repo, "rev-parse", "HEAD").stdout.strip() != expected_target_sha:
        raise SyncError(f"Checkout SHA changed: expected {expected_target_sha}, got {git(repo, 'rev-parse', 'HEAD').stdout.strip()}")

    policy = {
        "downstream": _validate_paths(preserve_paths, "preserve_paths", required=True),
        "upstream": _validate_paths(upstream_paths, "upstream_paths"),
        "append_only": _validate_paths(append_only_paths, "append_only_paths"),
    }
    # Reuse the same overlap guard as the profile parser.
    _validate_policy({
        "preserve_paths": policy["downstream"],
        "upstream_paths": policy["upstream"],
        "append_only_paths": policy["append_only"],
    })

    # Reject queued events whose target ref has moved; retry with the new event SHA.
    git(repo, "fetch", "--no-tags", "origin", f"+refs/heads/{target_branch}:refs/remotes/origin/{target_branch}")
    remote_target = git(repo, "rev-parse", f"refs/remotes/origin/{target_branch}").stdout.strip()
    if remote_target != expected_target_sha:
        if git(repo, "merge-base", "--is-ancestor", expected_target_sha, remote_target, check=False).returncode:
            raise SyncError(
                f"Target branch history changed since dispatch: expected {expected_target_sha}, "
                f"current {remote_target}; refusing a non-fast-forward target refresh"
            )
        # A queued event may be behind another normal target commit. Refresh only
        # when the event SHA is still an ancestor; never discard or rewrite target work.
        git(repo, "reset", "--hard", remote_target)
        expected_target_sha = remote_target

    git(repo, "remote", "remove", "upstream", check=False)
    git(repo, "remote", "add", "upstream", upstream_url)
    git(repo, "fetch", "--no-tags", "upstream", f"+refs/heads/{upstream_branch}:refs/remotes/upstream/{upstream_branch}")
    upstream_sha = git(repo, "rev-parse", f"refs/remotes/upstream/{upstream_branch}").stdout.strip()
    merge_base = git(repo, "merge-base", expected_target_sha, upstream_sha, check=False).stdout.strip()
    if not merge_base:
        raise SyncError("Target and upstream have no common Git ancestor; refusing an unrelated-history merge")
    if git(repo, "merge-base", "--is-ancestor", upstream_sha, expected_target_sha, check=False).returncode == 0:
        return {
            "status": "up-to-date", "changed": False, "target_sha": expected_target_sha,
            "upstream_sha": upstream_sha, "merge_base": merge_base,
            "directory_renames_disabled": disable_directory_renames,
            "preserve_paths": policy["downstream"],
        }

    git(repo, "config", "user.name", "github-actions[bot]")
    git(repo, "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    merge_args = ["merge", "--no-ff", "--no-commit", "--no-edit", upstream_sha]
    if disable_directory_renames:
        # Keep fork-added source files in their original package directory when
        # upstream relocates neighboring files. Kotlin package names do not
        # depend on source-directory layout, and auto-relocation creates false
        # semantic conflicts for downstream-only additions.
        merge_args = ["-c", "merge.directoryRenames=false", *merge_args]
    merge = git(repo, *merge_args, check=False)
    if merge.returncode:
        conflicts = git(repo, "diff", "--name-only", "--diff-filter=U", check=False).stdout.splitlines()
        if not conflicts:
            git(repo, "merge", "--abort", check=False)
            detail = merge.stderr.strip() or merge.stdout.strip()
            raise SyncError(f"Upstream merge failed without a conflict list: {detail}")
        try:
            unresolved = _resolve_conflicts(
                repo, conflicts, base_sha=merge_base, upstream_sha=upstream_sha, policy=policy,
            )
        except SyncError:
            git(repo, "merge", "--abort", check=False)
            raise
        if unresolved:
            git(repo, "merge", "--abort", check=False)
            raise SyncError(
                "Unresolved semantic conflicts; no merge commit was created and nothing was pushed. "
                "Add an explicit safe path policy or resolve these behaviors manually:\n"
                + "\n".join(f"  - {path}" for path in unresolved)
            )

    try:
        _restore_downstream_paths(repo, expected_target_sha, policy["downstream"])
        _restore_upstream_paths(repo, upstream_sha, policy["upstream"])
    except SyncError:
        git(repo, "merge", "--abort", check=False)
        raise
    remaining = git(repo, "diff", "--name-only", "--diff-filter=U", check=False).stdout.splitlines()
    if remaining:
        git(repo, "merge", "--abort", check=False)
        raise SyncError("Unresolved index conflicts after policy resolution:\n" + "\n".join(remaining))

    try:
        git(repo, "commit", "--no-edit")
    except SyncError:
        git(repo, "merge", "--abort", check=False)
        raise
    parents = git(repo, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    if len(parents) != 3 or parents[1] != expected_target_sha or parents[2] != upstream_sha:
        git(repo, "reset", "--hard", expected_target_sha, check=False)
        raise SyncError("Result is not the expected two-parent merge commit")
    if git(repo, "diff", "--quiet", expected_target_sha, "HEAD", "--", *policy["downstream"], check=False).returncode:
        git(repo, "reset", "--hard", expected_target_sha, check=False)
        raise SyncError("Downstream-owned paths changed in the resulting merge; refusing to push")
    if policy["upstream"] and git(repo, "diff", "--quiet", upstream_sha, "HEAD", "--", *policy["upstream"], check=False).returncode:
        git(repo, "reset", "--hard", expected_target_sha, check=False)
        raise SyncError("Upstream-owned paths differ from upstream after conflict resolution; refusing to push")

    final_sha = git(repo, "rev-parse", "HEAD").stdout.strip()
    if push:
        if not token:
            git(repo, "reset", "--hard", expected_target_sha, check=False)
            raise SyncError("GH_TOKEN is required for the non-force push")
        auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env = os.environ.copy()
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {auth}"
        env["GIT_TERMINAL_PROMPT"] = "0"
        # No force option: a concurrent target update rejects this push safely.
        try:
            git(repo, "push", "origin", f"HEAD:refs/heads/{target_branch}", env=env)
        except SyncError:
            git(repo, "reset", "--hard", expected_target_sha, check=False)
            raise

    return {
        "status": "merged", "changed": True, "target_sha": expected_target_sha,
        "upstream_sha": upstream_sha, "merge_base": merge_base, "merge_sha": final_sha,
        "preserve_paths": policy["downstream"], "upstream_paths": policy["upstream"],
        "append_only_paths": policy["append_only"],
        "directory_renames_disabled": disable_directory_renames, "pushed": push,
    }


def _gh_json(endpoint: str) -> dict[str, Any]:
    result = subprocess.run(
        ["gh", "api", endpoint], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=False, env=os.environ.copy(),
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
    parser = argparse.ArgumentParser(description="Safely merge a configured public upstream branch into a fork branch.")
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
        raise SyncError(f"Refusing target ref {target_ref_type}:{target_ref_name}; profile permits only branch {target_branch}")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", upstream_repository):
        raise SyncError(f"Invalid upstream repository in purpose profile: {upstream_repository!r}")
    if upstream_repository.casefold() == target_repository.casefold():
        raise SyncError("Upstream repository and target repository must be different")
    if not token:
        raise SyncError("Missing required secret GH_TOKEN — central GitHub token used for target repository synchronization")
    target_meta = _gh_json(f"repos/{target_repository}")
    if str(target_meta.get("id")) != target_repository_id:
        raise SyncError("Target repository ID does not match the immutable registry identity")
    upstream_meta = _gh_json(f"repos/{upstream_repository}")
    if upstream_meta.get("private") is True:
        raise SyncError("Configured upstream repository must be public")
    policy = _validate_policy(profile)
    result = synchronize(
        args.target_dir, upstream_url=f"https://github.com/{upstream_repository}.git",
        upstream_branch=upstream_branch, target_branch=target_branch,
        expected_target_sha=expected_sha, preserve_paths=policy["downstream"],
        upstream_paths=policy["upstream"], append_only_paths=policy["append_only"],
        disable_directory_renames=profile.get("disable_directory_renames") is True,
        push=True, token=token,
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
                handle.write(f"- Merge base: {result['merge_base']}\n")
                handle.write(f"- Merge commit: {result['merge_sha']}\n")
            handle.write(f"- Downstream-owned paths: {', '.join(policy['downstream'])}\n")
            handle.write(f"- Upstream-owned paths: {', '.join(policy['upstream']) or '(none)'}\n")
            handle.write(f"- Append-only paths: {', '.join(policy['append_only']) or '(none)'}\n")
            handle.write(f"- Directory rename detection disabled: {result['directory_renames_disabled']}\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (SyncError, json.JSONDecodeError) as exc:
        print(f"::error::{exc}", file=sys.stderr)
        raise SystemExit(1)
