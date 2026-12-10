#!/usr/bin/env python3
from __future__ import annotations

import base64
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def fail(message: str) -> None:
    print(f"::error::{message}", flush=True)
    raise SystemExit(1)


def run(*args: str, capture: bool = False, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(
        list(args),
        env=env,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return completed.stdout.strip() if capture else ""


def gh(*args: str, capture: bool = False) -> str:
    return run("gh", *args, capture=capture)


def git(*args: str, capture: bool = False, env: dict[str, str] | None = None) -> str:
    return run("git", *args, capture=capture, env=env)


def git_auth_env() -> dict[str, str]:
    """Environment that authenticates one git network command, leaving nothing on disk.

    The token travels as an http.extraheader injected through GIT_CONFIG_* variables, so it is never
    written to `.git/config` (where every later step, cache or artifact upload could read it) and never
    appears on a command line.
    """
    basic = base64.b64encode(f"x-access-token:{os.environ['GH_TOKEN']}".encode()).decode()
    return {
        **os.environ,
        # An empty extraHeader resets headers inherited from checkout's config.
        # Otherwise Git sends two Authorization headers and GitHub rejects both.
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": "",
        "GIT_CONFIG_KEY_1": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_1": f"AUTHORIZATION: basic {basic}",
    }


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def env_bool(name: str) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if value not in {"true", "false"}:
        fail(f"{name} must be true or false")
    return value == "true"


repo = os.environ.get("TARGET_REPOSITORY", "").strip()
target_sha = os.environ.get("TARGET_SHA", "").strip().lower()
build_version = os.environ.get("BUILD_VERSION", "").strip()
asset_glob = os.environ.get("ASSET_GLOB", "").strip()
title_prefix = os.environ.get("TITLE_PREFIX", "").strip()
asset_name_mode = os.environ.get("ASSET_NAME_MODE", "inject-version").strip()
notes_file = os.environ.get("NOTES_FILE", "").strip()
tag_prefix = os.environ.get("TAG_PREFIX", "")
prerelease = env_bool("PRERELEASE")
make_latest = env_bool("MAKE_LATEST")
migrate_legacy = env_bool("MIGRATE_LEGACY_BUILD_RELEASES")
# "patch" groups under MAJOR.MINOR.PATCH (patch-grouped-release); "minor" under MAJOR.MINOR.
group_level = os.environ.get("GROUP_LEVEL", "minor").strip()

if not os.environ.get("GH_TOKEN"):
    fail("github-token is required")
if not re.fullmatch(r"[^/]+/[^/]+", repo):
    fail("target-repository must be owner/name")
if not re.fullmatch(r"[0-9a-f]{40}", target_sha):
    fail("target-sha must be a full 40-character commit SHA")
match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)\.(\d+)", build_version)
if not match:
    fail("build-version must be MAJOR.MINOR.PATCH.BUILD")
if not asset_glob:
    fail("assets glob is required")
if not title_prefix:
    fail("title-prefix is required")
if group_level not in {"minor", "patch"}:
    fail("group-level must be minor or patch")
if asset_name_mode not in {"inject-version", "require-version"}:
    fail("asset-name-mode must be inject-version or require-version")

group_version = ".".join(match.groups()[: 3 if group_level == "patch" else 2])
# GitHub never lets a prerelease be the Latest release, so a prerelease asks for latest=false.
mark_latest = make_latest and not prerelease
build_tag = f"{tag_prefix}{build_version}"
group_tag = f"{tag_prefix}{group_version}"
group_title = f"{title_prefix} {group_version}"

raw_assets = [Path(item) for item in sorted(glob.glob(asset_glob, recursive=True)) if Path(item).is_file()]
if not raw_assets:
    fail(f"No release assets matched: {asset_glob}")


def contains_version(name: str, version: str) -> bool:
    """True when `version` appears in `name` as a whole version, not inside a longer one.

    A plain substring test would accept 1.2.3.40 or 11.2.3.4 for build 1.2.3.4.
    """
    pattern = r"(?<!\d)(?<!\d\.)" + re.escape(version) + r"(?!\.?\d)"
    return re.search(pattern, name) is not None


def name_with_version(name: str, version: str) -> str:
    if contains_version(name, version):
        return name
    for suffix in (".tar.gz", ".tar.xz", ".tar.bz2"):
        if name.endswith(suffix):
            return f"{name[:-len(suffix)]}-{version}{suffix}"
    path = Path(name)
    if path.suffix:
        return f"{path.stem}-{version}{path.suffix}"
    return f"{name}-{version}"


asset_stage = Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir())) / "minor-grouped-assets"
if asset_stage.exists():
    shutil.rmtree(asset_stage)
asset_stage.mkdir(parents=True, exist_ok=True)
assets: list[Path] = []
asset_sources: dict[str, Path] = {}
for asset in raw_assets:
    if contains_version(asset.name, build_version):
        final_name = asset.name
    elif asset_name_mode == "require-version":
        fail(
            f"Asset {asset.name!r} does not contain exact build version {build_version}; "
            "refusing a collision-prone grouped release"
        )
    else:
        final_name = name_with_version(asset.name, build_version)
    # Release assets are flat: two matched files with one name would silently publish
    # only one of them (and staging would overwrite the first copy).
    if final_name in asset_sources:
        fail(
            f"Assets {asset_sources[final_name]} and {asset} would both be published as "
            f"{final_name!r}; give them distinct names"
        )
    asset_sources[final_name] = asset
    if final_name == asset.name:
        assets.append(asset)
        continue
    staged = asset_stage / final_name
    shutil.copy2(asset, staged)
    assets.append(staged)

git("config", "user.name", "github-actions[bot]")
git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
git("remote", "set-url", "origin", f"https://github.com/{repo}.git")
git("fetch", "--force", "--tags", "origin", env=git_auth_env())


def tag_target(tag: str) -> str | None:
    completed = subprocess.run(
        ["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if completed.returncode != 0:
        return None
    return git("rev-list", "-n", "1", tag, capture=True).lower()


def ensure_immutable_tag(tag: str, sha: str, message: str) -> None:
    existing = tag_target(tag)
    if existing is not None:
        if existing != sha:
            fail(f"Immutable tag {tag} already points to {existing}; refusing to move it to {sha}")
        return
    git("tag", "-a", tag, sha, "-m", message)
    ref = f"refs/tags/{tag}"
    push = subprocess.run(
        ["git", "push", "origin", ref],
        env=git_auth_env(),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if push.returncode == 0:
        return

    # GitHub can refuse a tag push from a GitHub App token that lacks `workflows`
    # permission when the tagged history touches `.github/workflows`, even though the
    # tag only names a commit that is already on the remote. Try the Git database API
    # first. Never move an existing immutable tag: an exact existing ref is retained only
    # if it already points at the same commit.
    print(f"Git push of {ref} was rejected: {push.stderr.strip()}", flush=True)

    def remote_commit() -> str | None:
        result = subprocess.run(
            ["gh", "api", f"repos/{repo}/git/ref/tags/{tag}"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if result.returncode != 0:
            return None
        response = json.loads(result.stdout)
        if not isinstance(response, dict) or response.get("ref") != ref:
            return None
        obj = response.get("object") or {}
        if obj.get("type") == "tag":
            peeled = subprocess.run(
                ["gh", "api", f"repos/{repo}/git/tags/{obj.get('sha')}"],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            if peeled.returncode != 0:
                return None
            return str((json.loads(peeled.stdout).get("object") or {}).get("sha") or "").lower() or None
        return str(obj.get("sha") or "").lower() or None

    def retain_if_same(reason: str) -> bool:
        existing_remote = remote_commit()
        if existing_remote is None:
            return False
        if existing_remote != sha:
            fail(f"Immutable tag {tag} already points to {existing_remote}; refusing to move it to {sha}")
        print(f"Immutable tag {tag} {reason}; retaining it.", flush=True)
        return True

    if retain_if_same("already exists"):
        return

    try:
        tag_object = json.loads(
            gh(
                "api", "--method", "POST", f"repos/{repo}/git/tags",
                "-f", f"tag={tag}",
                "-f", f"message={message}",
                "-f", f"object={sha}",
                "-f", "type=commit",
                capture=True,
            )
        )
        tag_sha = tag_object.get("sha")
        if not isinstance(tag_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", tag_sha):
            fail(f"GitHub returned no valid annotated tag object for {tag}")
        gh(
            "api", "--method", "POST", f"repos/{repo}/git/refs",
            "-f", f"ref={ref}", "-f", f"sha={tag_sha}",
        )
    except subprocess.CalledProcessError:
        if retain_if_same("appeared concurrently"):
            return
        # GitHub refuses ref creation by an Actions token when the tagged history touches
        # workflow files. The grouped release carries its own tag, so a missing per-build
        # tag must not block publishing the assets. The local tag made above never reached
        # the remote, so it is removed: write_notes() lists local tags and must not advertise it.
        git("tag", "-d", tag)
        print(
            f"::warning::Could not create build tag {tag}; publishing the grouped release without it.",
            flush=True,
        )


def ensure_group_tag() -> None:
    if tag_target(group_tag) is not None:
        return
    git("tag", "-a", group_tag, target_sha, "-m", f"{group_title} grouped release")
    ref = f"refs/tags/{group_tag}"
    push = subprocess.run(
        ["git", "push", "origin", ref],
        env=git_auth_env(),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if push.returncode == 0:
        return

    # GitHub can reject an otherwise valid grouped tag push with only "(failed)".
    # Do not force-push or move a grouped tag: first check whether a concurrent
    # publisher created it, then try the Git database API with the same token.
    print(f"Git push of {ref} was rejected: {push.stderr.strip()}", flush=True)

    def exists_remotely() -> bool:
        result = subprocess.run(
            ["gh", "api", f"repos/{repo}/git/ref/tags/{group_tag}"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if result.returncode != 0:
            return False
        response = json.loads(result.stdout)
        # GitHub's single-ref GET also returns prefix matches. An exact match
        # is required, or 0.12.35.1 would impersonate missing 0.12.35.
        return isinstance(response, dict) and response.get("ref") == ref

    if exists_remotely():
        print(f"Grouped tag {group_tag} already exists; retaining it.", flush=True)
        return

    try:
        # Preserve the existing annotated-tag contract, even when using REST
        # to create the ref rather than Git transport.
        tag_object = json.loads(
            gh(
                "api", "--method", "POST", f"repos/{repo}/git/tags",
                "-f", f"tag={group_tag}",
                "-f", f"message={group_title} grouped release",
                "-f", f"object={target_sha}",
                "-f", "type=commit",
                capture=True,
            )
        )
        tag_sha = tag_object.get("sha")
        if not isinstance(tag_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", tag_sha):
            fail(f"GitHub returned no valid annotated tag object for {group_tag}")
        gh(
            "api", "--method", "POST", f"repos/{repo}/git/refs",
            "-f", f"ref={ref}", "-f", f"sha={tag_sha}",
        )
    except subprocess.CalledProcessError:
        if exists_remotely():
            print(f"Grouped tag {group_tag} appeared concurrently; retaining it.", flush=True)
            return
        fail(f"Could not create grouped tag {group_tag} via Git push or GitHub API")


def draft_release_json(tag: str) -> dict | None:
    """A draft release for `tag`, or None.

    `releases/tags/{tag}` returns published releases only, so a draft left behind by an interrupted
    `gh release create` (which uploads to a draft and publishes last) is invisible to it. Drafts are
    listed newest first, so a few pages cover any realistic backlog.
    """
    for page in range(1, 6):
        completed = subprocess.run(
            ["gh", "api", f"repos/{repo}/releases?per_page=100&page={page}"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if completed.returncode != 0:
            fail(f"Could not list releases to look for a draft of {tag}: {(completed.stderr or '').strip()}")
        items = json.loads(completed.stdout)
        if not isinstance(items, list):
            return None
        for item in items:
            if isinstance(item, dict) and item.get("draft") and item.get("tag_name") == tag:
                return item
        if len(items) < 100:
            return None
    return None


def release_json(tag: str) -> dict | None:
    completed = subprocess.run(
        ["gh", "api", f"repos/{repo}/releases/tags/{tag}"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if completed.returncode != 0:
        # Only a genuine 404 means "no published release"; an auth, rate-limit or server error must
        # not turn into a create attempt or a silently skipped migration.
        if "HTTP 404" in (completed.stderr or ""):
            return draft_release_json(tag)
        fail(f"Could not look up the release for tag {tag}: {(completed.stderr or '').strip()}")
    return json.loads(completed.stdout)


def write_notes(path: Path) -> None:
    tags = git("tag", "-l", f"{tag_prefix}{group_version}.*", "--sort=-v:refname", capture=True)
    exact_pattern = re.compile(
        "^" + re.escape(tag_prefix + group_version) + (r"\.\d+$" if group_level == "patch" else r"\.\d+\.\d+$")
    )
    exact_tags = [tag for tag in tags.splitlines() if exact_pattern.fullmatch(tag)]

    lines = [
        f"# {group_title}",
        "",
        f"All immutable **{group_version}.x** builds"
        + ("" if group_level == "patch" else ", across every patch,")
        + " are grouped in this release.",
        "",
        f"Latest published build in this run: **{build_version}** from commit {target_sha}.",
        "",
        "## Immutable build tags",
    ]
    lines.extend(f"- {tag}" for tag in exact_tags)
    note_path = Path(notes_file) if notes_file else None
    if note_path and note_path.is_file() and note_path.stat().st_size:
        lines.extend(["", f"## Changes in {build_version}", note_path.read_text(encoding="utf-8")])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def newer_build_published() -> bool:
    """True when a later exact build of this group is already tagged.

    A rerun of an older build then only adds its own assets; it must not rewrite the
    release's title, notes or flags with its older metadata.
    """
    exact_pattern = re.compile(
        "^" + re.escape(tag_prefix + group_version) + (r"\.\d+$" if group_level == "patch" else r"\.\d+\.\d+$")
    )
    tags = git("tag", "-l", f"{tag_prefix}{group_version}.*", capture=True)
    current = version_key(build_version)
    return any(
        version_key(tag[len(tag_prefix):]) > current
        for tag in tags.splitlines()
        if exact_pattern.fullmatch(tag)
    )


def release_flags() -> list[str]:
    # Explicit values on both create and edit: omitting --latest lets GitHub pick Latest
    # automatically, and omitting --prerelease never clears an existing prerelease flag.
    return [
        f"--prerelease={'true' if prerelease else 'false'}",
        f"--latest={'true' if mark_latest else 'false'}",
    ]


def edit_release(notes_path: Path) -> None:
    if newer_build_published():
        print(f"A newer {group_version} build already updated {group_tag}; keeping its title and notes.")
        return
    args = [
        "release",
        "edit",
        group_tag,
        "--repo",
        repo,
        "--title",
        group_title,
        "--notes-file",
        str(notes_path),
        *release_flags(),
    ]
    gh(*args)


def ensure_group_release(notes_path: Path) -> None:
    if release_json(group_tag) is not None:
        edit_release(notes_path)
        return
    # Create the release together with this build's assets: gh uploads them to a draft and
    # publishes only once they are all in, so a new group is never public while empty.
    args = [
        "release",
        "create",
        group_tag,
        "--repo",
        repo,
        "--verify-tag",
        "--title",
        group_title,
        "--notes-file",
        str(notes_path),
        *release_flags(),
        *(str(asset) for asset in assets),
    ]
    try:
        gh(*args)
    except subprocess.CalledProcessError:
        # A concurrent publisher of the same group may have created the release first.
        if release_json(group_tag) is None:
            raise
        print(f"Release {group_tag} appeared concurrently; adding this build to it.", flush=True)
        edit_release(notes_path)


def github_asset_name(name: str) -> str:
    """The name GitHub stores an asset under: whitespace in an uploaded file name becomes a dot."""
    return re.sub(r"\s", ".", name)


def existing_asset(tag: str, name: str) -> dict | None:
    """The asset already on `tag` for a local file `name`, matched by the name GitHub would store."""
    release = release_json(tag)
    if release is None:
        return None
    wanted = github_asset_name(name)
    return next(
        (asset for asset in release.get("assets", []) if github_asset_name(str(asset.get("name") or "")) == wanted),
        None,
    )


def already_published(tag: str, file: Path) -> bool:
    """True when `tag` already holds identical bytes under this name; fails on different bytes."""
    local_digest = sha256(file)
    remote = existing_asset(tag, file.name)
    if remote is None:
        return False
    digest = str(remote.get("digest") or "")
    if digest == f"sha256:{local_digest}":
        print(f"Asset {file.name} already exists with identical SHA-256; keeping it.")
        return True
    if digest.startswith("sha256:"):
        fail(f"Grouped release already contains different bytes for {file.name}")
    with tempfile.TemporaryDirectory(prefix="minor-release-compare-") as directory:
        gh(
            "release",
            "download",
            tag,
            "--repo",
            repo,
            "--pattern",
            str(remote["name"]),
            "--dir",
            directory,
        )
        downloaded = Path(directory) / str(remote["name"])
        if not downloaded.is_file() or sha256(downloaded) != local_digest:
            fail(f"Grouped release already contains different bytes for {file.name}")
    print(f"Asset {file.name} already exists with identical bytes; keeping it.")
    return True


def upload_idempotently(tag: str, file: Path) -> None:
    if not already_published(tag, file):
        gh("release", "upload", tag, str(file), "--repo", repo)


def legacy_release_tags() -> list[str]:
    pages = json.loads(
        gh(
            "api",
            "--paginate",
            "--slurp",
            f"repos/{repo}/releases?per_page=100",
            capture=True,
        )
    )
    payload = [item for page in pages for item in page]
    # Minor level matches both old one-release-per-build tags (MAJOR.MINOR.PATCH.BUILD) and old
    # one-release-per-patch tags (MAJOR.MINOR.PATCH). Patch level matches per-build tags only.
    suffix = r"\.\d+$" if group_level == "patch" else r"\.\d+(?:\.\d+)?$"
    pattern = re.compile("^" + re.escape(tag_prefix + group_version) + suffix)
    return sorted(
        {
            str(item.get("tag_name"))
            for item in payload
            if pattern.fullmatch(str(item.get("tag_name") or ""))
            and str(item.get("tag_name")) != group_tag
        }
    )


def migrate_release(tag: str) -> None:
    release = release_json(tag)
    if release is None:
        return
    with tempfile.TemporaryDirectory(prefix="legacy-build-release-") as directory:
        if release.get("assets"):
            gh("release", "download", tag, "--repo", repo, "--dir", directory)
            legacy_version = tag[len(tag_prefix):] if tag.startswith(tag_prefix) else tag
            for file in sorted(Path(directory).iterdir()):
                if not file.is_file():
                    continue
                if not contains_version(file.name, legacy_version):
                    renamed = Path(directory) / name_with_version(file.name, legacy_version)
                    file.rename(renamed)
                    file = renamed
                upload_idempotently(group_tag, file)
    # Deliberately omit --cleanup-tag. Exact build tags remain immutable and discoverable.
    gh("release", "delete", tag, "--repo", repo, "--yes")


def refuse_immutable_additions() -> None:
    """Fail before writing anything when the group release is immutable and this build adds to it.

    With the repository's "Immutable releases" setting on, a published release's assets can no
    longer change, so a later build of the same group can only be refused. Refusing here, before
    any tag or upload, avoids leaving a build tag and a half-published release behind. A rerun
    whose assets are all already there with identical bytes is not an addition and goes ahead.
    """
    release = release_json(group_tag)
    if release is None or not release.get("immutable"):
        return
    additions = [asset.name for asset in assets if not already_published(group_tag, asset)]
    if migrate_legacy and legacy_release_tags():
        additions.append("assets migrated from legacy build releases")
    if additions:
        fail(
            f"Release {group_tag} is immutable (the repository's \"Immutable releases\" setting), "
            f"so this build cannot be added to it: {', '.join(additions)}. Turn the setting off "
            "to group later builds, or release them under a new version."
        )


refuse_immutable_additions()
ensure_immutable_tag(build_tag, target_sha, f"{title_prefix} {build_version}")
ensure_group_tag()

with tempfile.TemporaryDirectory(prefix="minor-release-notes-") as directory:
    release_notes = Path(directory) / "notes.md"
    write_notes(release_notes)
    ensure_group_release(release_notes)

    if migrate_legacy:
        for legacy_tag in legacy_release_tags():
            print(f"Migrating legacy release {legacy_tag} into {group_tag}; preserving its tag.")
            migrate_release(legacy_tag)

    # Check every asset against the release before uploading any, so a conflict on one
    # name never leaves the release holding part of a rejected build.
    missing = [asset for asset in assets if not already_published(group_tag, asset)]
    for asset in missing:
        gh("release", "upload", group_tag, str(asset), "--repo", repo)

    write_notes(release_notes)
    edit_release(release_notes)
    # A draft reused from an interrupted run is published only now that every asset is in.
    leftover = release_json(group_tag)
    if leftover is not None and leftover.get("draft"):
        gh("release", "edit", group_tag, "--repo", repo, "--draft=false")

print(f"Grouped {build_tag} under GitHub Release {group_tag}.")
