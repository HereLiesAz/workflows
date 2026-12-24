#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

CANONICAL_KEYS = ("versionMajor", "versionMinor", "versionPatch", "versionBuild")
ALIASES = {
    "versionMajor": ("versionMajor", "MAJOR", "VERSION_MAJOR", "major"),
    "versionMinor": ("versionMinor", "MINOR", "VERSION_MINOR", "minor"),
    "versionPatch": ("versionPatch", "PATCH", "VERSION_PATCH", "patch"),
    "versionBuild": ("versionBuild", "BUILD", "BUILD_NUMBER", "VERSION_BUILD", "build"),
}
VERSION_RE = re.compile(r"(?<!\d)(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?(?!\d)")
FEATURE_RE = re.compile(
    r"(?im)(?:^|\n)\s*(?:"
    r"(?:feat|feature)(?:\([^\n)]*\))?!?:|"
    r"\[(?:minor|feature)\]|"
    r"version(?:[-_ ]impact)?\s*:\s*(?:minor|feature)"
    r")"
)


@dataclass(frozen=True, order=True)
class Version:
    major: int
    minor: int
    patch: int
    build: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}.{self.build}"

    @property
    def android_version_code(self) -> int:
        if not (0 <= self.major <= 20):
            raise ValueError("major must be between 0 and 20 for Android versionCode encoding")
        if not (0 <= self.minor <= 99):
            raise ValueError("minor must be between 0 and 99 for Android versionCode encoding")
        if not (0 <= self.patch <= 99):
            raise ValueError("patch must be between 0 and 99 for Android versionCode encoding")
        if not (0 <= self.build <= 9999):
            raise ValueError("build must be between 0 and 9999 for Android versionCode encoding")
        value = self.major * 100_000_000 + self.minor * 1_000_000 + self.patch * 10_000 + self.build
        if value > 2_100_000_000:
            raise ValueError("encoded Android versionCode exceeds Google Play's limit")
        return value


def run(*args: str, check: bool = True, cwd: Path | None = None) -> str:
    # GitHub's API occasionally returns transient 5xx responses. Retrying these
    # prevents a brief service interruption from failing version-contract runs.
    attempts = 4
    for attempt in range(attempts):
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        output = f"{proc.stdout}{proc.stderr}"
        transient = proc.returncode != 0 and re.search(
            r"HTTP (?:502|503|504)|Bad Gateway|Service Unavailable|Gateway Timeout",
            output,
            re.IGNORECASE,
        )
        if not check or proc.returncode == 0 or not transient or attempt == attempts - 1:
            break
        time.sleep(2 ** attempt)
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"command failed ({proc.returncode}): {' '.join(args)}\n{proc.stdout}{proc.stderr}"
        )
    return proc.stdout.strip()


def parse_property_lines(text: str) -> tuple[list[str], dict[str, str]]:
    lines = text.splitlines()
    values: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip()
    return lines, values


def _first_int(values: dict[str, str], names: Iterable[str]) -> int | None:
    for name in names:
        raw = values.get(name)
        if raw is None:
            continue
        if re.fullmatch(r"\d+", raw):
            return int(raw)
    return None


def version_from_properties(text: str) -> Version | None:
    _, values = parse_property_lines(text)
    major = _first_int(values, ALIASES["versionMajor"])
    if major is None:
        return None
    minor = _first_int(values, ALIASES["versionMinor"])
    patch = _first_int(values, ALIASES["versionPatch"])
    build = _first_int(values, ALIASES["versionBuild"])
    return Version(
        major,
        0 if minor is None else minor,
        0 if patch is None else patch,
        0 if build is None else build,
    )


def version_from_text(text: str) -> Version | None:
    found: list[Version] = []
    for match in VERSION_RE.finditer(text):
        found.append(
            Version(
                int(match.group(1)),
                int(match.group(2)),
                int(match.group(3)),
                int(match.group(4) or 0),
            )
        )
    return max(found) if found else None


def render_properties(existing: str, version: Version) -> str:
    lines, _ = parse_property_lines(existing)
    if not existing.strip():
        lines = [
            "# Canonical version: major.minor.patch.build",
            "# Major is owner-managed; minor is AI-managed for features; patch and build advance together. Patch resets on a minor or major advance; build never resets.",
        ]
    canonical = {
        "versionMajor": str(version.major),
        "versionMinor": str(version.minor),
        "versionPatch": str(version.patch),
        "versionBuild": str(version.build),
    }
    alias_values: dict[str, str] = {}
    for canonical_key, aliases in ALIASES.items():
        for alias in aliases:
            alias_values[alias] = canonical[canonical_key]

    seen_canonical: set[str] = set()
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if "=" not in stripped or stripped.startswith("#"):
            out.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key == "versionName":
            # Android repositories keep the user-visible name in this file too. It is a pure
            # function of the four fields, so it is written in the same commit as they are: the
            # file never sits at a fields-say-X, name-says-Y midpoint between this commit and the
            # post-publish versionCode record.
            out.append(f"versionName={version}")
        elif key == "versionMinorLast":
            out.append(f"{key}={version.minor}")
        elif key in alias_values:
            canonical_key = next(k for k, aliases in ALIASES.items() if key in aliases)
            if key == canonical_key:
                seen_canonical.add(canonical_key)
            out.append(f"{key}={alias_values[key]}")
        else:
            out.append(line)

    missing = [key for key in CANONICAL_KEYS if key not in seen_canonical]
    if missing:
        prefix = [f"{key}={canonical[key]}" for key in missing]
        if out and out[0].strip():
            prefix.append("")
        out = prefix + out
    return "\n".join(out).rstrip() + "\n"


def state_payload(source_sha: str, version: Version, run_id: str, trigger_id: str = "", *, migrated: bool = False) -> str:
    payload = {
        "schema": 2 if migrated else 1,
        "source_sha": source_sha,
        "version": str(version),
        "run_id": run_id,
    }
    if trigger_id:
        payload["trigger_id"] = trigger_id
    return json.dumps(
        payload,
        indent=2,
        sort_keys=True,
    ) + "\n"


def parse_state(text: str) -> tuple[str, Version | None]:
    try:
        data = json.loads(text)
    except Exception:
        return "", None
    if not isinstance(data, dict):
        return "", None
    source_sha = str(data.get("source_sha") or "")
    version = version_from_text(str(data.get("version") or ""))
    return source_sha, version


def recorded_for_trigger(state_text: str, target_sha: str, trigger_id: str) -> Version | None:
    """Version already recorded for this commit by this same triggering event.

    One push can start several compilations of one commit (a Play bundle and a GitHub
    APK), each dispatched from the same webhook delivery. The first to reach the contract
    advances it; the rest reuse what it recorded, so every artifact from one event carries
    one version. A new event on the same commit (a manual rebuild) still advances the build.
    """
    if not trigger_id:
        return None
    try:
        data = json.loads(state_text)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if str(data.get("source_sha") or "") != target_sha or str(data.get("trigger_id") or "") != trigger_id:
        return None
    return version_from_text(str(data.get("version") or ""))


def published_version_floor(previous: Version, tags: str, assets: str, repository: str) -> Version:
    """Recover counters from exact four-part tags and product-named release assets.

    Older desktop releases may use rolling tags, so the asset filename is the only
    published four-part identity. Three-part native installer versions and unrelated
    dependency names are deliberately excluded. Build is a lifetime high-water mark.
    """
    tag_re = re.compile(r"(?:desktop-v|v)?(\d+\.\d+\.\d+\.\d+)")
    asset_re = re.compile(
        re.escape(repository.rsplit("/", 1)[-1]) + r"[-_.]v?(\d+\.\d+\.\d+\.\d+)(?=[-_.]|$)",
        re.IGNORECASE,
    )
    observed = [previous]
    for lines, pattern in ((tags, tag_re), (assets, asset_re)):
        for line in lines.splitlines():
            match = pattern.fullmatch(line) if pattern is tag_re else pattern.match(line)
            if match:
                observed.append(Version(*(int(part) for part in match.group(1).split("."))))
    highest = max(observed)
    return Version(highest.major, highest.minor, highest.patch, max(item.build for item in observed))


def git_show(ref: str, path: str) -> str:
    return run("git", "show", f"{ref}:{path}", check=False)


def commit_message(sha: str) -> str:
    return run("git", "show", "-s", "--format=%B", sha)


def commit_messages(previous_source_sha: str, target_sha: str) -> str:
    if previous_source_sha and previous_source_sha != target_sha:
        ancestor = subprocess.run(
            ["git", "merge-base", "--is-ancestor", previous_source_sha, target_sha],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if ancestor.returncode == 0:
            messages = run(
                "git",
                "log",
                "--format=%B%x00",
                f"{previous_source_sha}..{target_sha}",
                check=False,
            )
            if messages:
                return messages
    return commit_message(target_sha)


def classify_next(
    previous: Version,
    previous_source_sha: str,
    target_sha: str,
    source_version: Version | None,
    message: str,
    *,
    explicit_line_change: bool = False,
) -> tuple[Version, str]:
    """Allocate the next version without overriding an explicit owner-managed line edit."""
    source = source_version
    floor = max(previous.build, source.build if source else 0)
    if (
        explicit_line_change
        and source is not None
        and (source.major, source.minor) < (previous.major, previous.minor)
    ):
        bump = "major" if source.major != previous.major else "minor"
        return (
            Version(source.major, source.minor, source.patch + 1, floor + 1),
            bump,
        )
    if source is not None and source.major > previous.major:
        return advance_continuous(previous, Version(source.major, 0, 0, floor))
    if source is not None and (source.major, source.minor) > (previous.major, previous.minor):
        return advance_continuous(previous, source)
    if previous_source_sha != target_sha and FEATURE_RE.search(message):
        return advance_continuous(previous, Version(previous.major, previous.minor + 1, 0, floor))
    return advance_continuous(previous, source)


def source_version_line_changed(
    previous_source_sha: str, target_sha: str, source_version: Version | None
) -> bool:
    """True only when an in-order source commit explicitly changes major/minor."""
    if not previous_source_sha or previous_source_sha == target_sha or source_version is None:
        return False
    ancestor = subprocess.run(
        ["git", "merge-base", "--is-ancestor", previous_source_sha, target_sha],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if ancestor.returncode != 0:
        # A stale or unrelated build must never roll persisted version state backwards.
        return False
    prior_source = version_from_properties(git_show(previous_source_sha, "version.properties"))
    return prior_source is not None and (
        source_version.major, source_version.minor
    ) != (prior_source.major, prior_source.minor)


def advance_continuous(previous: Version, source: Version | None) -> tuple[Version, str]:
    """One counter rule: patch and lifetime build advance for every new allocation."""
    if source and (source.major, source.minor) > (previous.major, previous.minor):
        return Version(source.major, source.minor, 0, max(previous.build, source.build) + 1), ("major" if source.major > previous.major else "minor")
    patch = max(previous.patch, source.patch if source and
                (source.major, source.minor) == (previous.major, previous.minor) else 0)
    return Version(previous.major, previous.minor, patch + 1,
                   max(previous.build, source.build if source else 0) + 1), "patch"


def write_github_file(path: str | None, values: dict[str, str]) -> None:
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def default_branch(repository: str) -> str:
    return run("gh", "api", f"repos/{repository}", "--jq", ".default_branch")


def resolve_state_branch(
    repository: str, ref_name: str, ref_type: str, default_branch_only: bool = False
) -> tuple[str, bool, bool]:
    """Where version state is read from, whether this run may write it, and whether the ref is
    the default branch.

    Normally a branch build keeps its own state on that branch. With default_branch_only (release
    families that publish), state lives only on the default branch: a build of any other ref reads
    it there, computes the same next version, and writes nothing.
    """
    default = default_branch(repository)
    on_default = ref_type == "branch" and ref_name == default
    if default_branch_only:
        return default, on_default, on_default
    if ref_type == "branch" and ref_name:
        return ref_name, True, on_default
    return default, True, on_default


def apply_contract(
    repository: str,
    target_sha: str,
    ref_name: str,
    ref_type: str,
    workspace: Path,
    run_id: str,
    max_attempts: int = 8,
    trigger_id: str = "",
    default_branch_only: bool = False,
    persist_version_state: bool = True,
) -> tuple[Version, str]:
    os.chdir(workspace)
    state_branch, persist, on_default_branch = resolve_state_branch(repository, ref_name, ref_type, default_branch_only)
    run("gh", "auth", "setup-git")

    for attempt in range(1, max_attempts + 1):
        run("git", "fetch", "--force", "origin", f"refs/heads/{state_branch}:refs/remotes/origin/{state_branch}")
        branch_ref = f"origin/{state_branch}"

        persisted_props = git_show(branch_ref, "version.properties")
        persisted_state = git_show(branch_ref, ".version-state.json")
        previous = version_from_properties(persisted_props)
        state_source, state_version = parse_state(persisted_state)
        recorded = recorded_for_trigger(persisted_state, target_sha, trigger_id)

        source_props = git_show(target_sha, "version.properties")
        source_version = version_from_properties(source_props)
        _, source_values = parse_property_lines(source_props)
        continuous = source_values.get("versionCounterPolicy") == "continuous"

        if previous is None:
            previous = source_version or version_from_text(
                run("git", "tag", "--sort=-version:refname", check=False)
            ) or Version(0, 0, 0, 0)

        if state_version is not None:
            # Legacy state may lag the checked-in properties. Preserve its allocated
            # line for bump classification, but never regress an observed build counter.
            patch = max(state_version.patch, previous.patch) if (
                state_version.major, state_version.minor
            ) == (previous.major, previous.minor) else state_version.patch
            previous = Version(state_version.major, state_version.minor, patch,
                               max(state_version.build, previous.build))
        if not state_source:
            state_source = target_sha

        # Owner-managed major/minor edits are authoritative, including intentional
        # downgrades such as 1.0 -> 0.3. Only accept them from a descendant of the
        # previously processed source commit; stale builds cannot roll the line back.
        explicit_line_change = source_version_line_changed(
            state_source, target_sha, source_version
        )

        # Migrate old counters before allocating the first new version. Some old
        # publishers reset build on every patch or only stored it in release assets.
        # Read actual publication evidence once; a failure must not allocate a lower build.
        try:
            migrated = json.loads(persisted_state).get("schema") == 2
        except (ValueError, AttributeError):
            migrated = False
        if recorded is None and not migrated and not explicit_line_change:
            floor = published_version_floor(
                previous,
                run("git", "tag", "--list"),
                run("gh", "api", "--paginate", f"repos/{repository}/releases?per_page=100",
                    "--jq", ".[] | .assets[]?.name"),
                repository,
            )
            if (floor.major, floor.minor) > (previous.major, previous.minor):
                # A release on the newer line is already evidence that it began.
                state_source = target_sha
            previous = floor

        if recorded is not None:
            version, bump = recorded, "reuse"
        elif explicit_line_change and source_version is not None and (
            source_version.major, source_version.minor
        ) < (previous.major, previous.minor):
            version, bump = classify_next(
                previous, state_source, target_sha, source_version, "", explicit_line_change=True
            )
        elif continuous:
            if on_default_branch and state_source != target_sha and state_version is not None and subprocess.run(
                ["git", "merge-base", "--is-ancestor", target_sha, state_source],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ).returncode == 0:
                raise RuntimeError("Superseded source: refusing to allocate a newer version to an older revision")
            version, bump = advance_continuous(previous, source_version)
        else:
            version, bump = classify_next(
                previous,
                state_source,
                target_sha,
                source_version,
                commit_messages(state_source, target_sha),
                explicit_line_change=explicit_line_change,
            )

        # Fail early if this build may need an Android versionCode.
        try:
            android_code = version.build if continuous else version.android_version_code
            if continuous and not 1 <= android_code <= 2_100_000_000:
                raise ValueError("Android versionCode exceeds supported range")
        except ValueError:
            android_code = -1

        # A reused version is already recorded; nothing to commit. A non-default ref of a
        # default-branch-only family never writes version state.
        if recorded is None and persist and persist_version_state:
            run("git", "switch", "--detach", branch_ref)
            rendered = render_properties(persisted_props or source_props, version)
            if continuous:
                rendered = re.sub(r"(?m)^versionMinorLast=.*\n?", "", rendered)
                rendered += f"versionMinorLast={version.minor}\n"
            Path("version.properties").write_text(
                rendered,
                encoding="utf-8",
            )
            Path(".version-state.json").write_text(
                state_payload(target_sha, version, run_id, trigger_id, migrated=True),
                encoding="utf-8",
            )
            run("git", "config", "user.name", "github-actions[bot]")
            run("git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
            run("git", "add", "version.properties", ".version-state.json")

            if run("git", "diff", "--cached", "--quiet", check=False) == "":
                # diff --quiet writes no output on both success/failure; inspect return code instead.
                pass
            proc = subprocess.run(["git", "diff", "--cached", "--quiet"])
            if proc.returncode != 0:
                run(
                    "git",
                    "commit",
                    "-m",
                    f"chore(version): {version} ({bump}) [skip ci]",
                )
                push = subprocess.run(
                    ["git", "push", "origin", f"HEAD:refs/heads/{state_branch}"],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                if push.returncode != 0:
                    if attempt == max_attempts:
                        raise RuntimeError(
                            f"could not persist version after {max_attempts} attempts:\n"
                            f"{push.stdout}{push.stderr}"
                        )
                    time.sleep(min(attempt * 2, 10))
                    continue

        outputs = {
            "version": str(version),
            "major": str(version.major),
            "minor": str(version.minor),
            "patch": str(version.patch),
            "build": str(version.build),
            "bump": bump,
            "state_branch": state_branch,
            "android_version_code": str(android_code),
            "persisted": str(persist and persist_version_state and recorded is None).lower(),
            "on_default_branch": str(on_default_branch).lower(),
        }
        write_github_file(os.environ.get("GITHUB_OUTPUT"), outputs)
        write_github_file(
            os.environ.get("GITHUB_ENV"),
            {
                "VERSION": str(version),
                "VERSION_MAJOR": str(version.major),
                "VERSION_MINOR": str(version.minor),
                "VERSION_PATCH": str(version.patch),
                "VERSION_BUILD": str(version.build),
                "ANDROID_VERSION_CODE": str(android_code),
            },
        )
        return version, bump

    raise RuntimeError("version contract retry loop exhausted")


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply the HereLiesAz major.minor.patch.build contract.")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--target-sha", required=True)
    parser.add_argument("--ref-name", default="")
    parser.add_argument("--ref-type", default="")
    parser.add_argument("--workspace", default=".")
    parser.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    parser.add_argument(
        "--trigger-id",
        default="",
        help="triggering event (webhook delivery); runs sharing one reuse one version",
    )
    parser.add_argument(
        "--default-branch-only",
        default="false",
        help="true: keep version state only on the default branch; other refs write nothing",
    )
    parser.add_argument(
        "--persist-version-state", default="true",
        help="false: compute a version without writing root version.properties or .version-state.json",
    )
    args = parser.parse_args()

    version, bump = apply_contract(
        repository=args.repository,
        target_sha=args.target_sha,
        ref_name=args.ref_name,
        ref_type=args.ref_type,
        workspace=Path(args.workspace).resolve(),
        run_id=args.run_id,
        trigger_id=args.trigger_id,
        default_branch_only=args.default_branch_only.strip().lower() == "true",
        persist_version_state=args.persist_version_state.strip().lower() == "true",
    )
    print(f"{version} ({bump})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
