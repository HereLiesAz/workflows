#!/usr/bin/env python3
"""The single Android versioning rule (see action.yml). Pure functions are unit-tested in
scripts/test_android_version.py; I/O lives in main()."""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROPERTY_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*=\s*(.*?)\s*$")


def parse_properties(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if line.lstrip().startswith(("#", "!")):
            continue
        match = PROPERTY_RE.match(line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


def _int(value: str | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def recorded_pair(props: dict[str, str]) -> tuple[int, list[int]]:
    """The last published versionCode and versionName fields recorded in the repository."""
    # Legacy Android projects may keep their authoritative version in
    # app/version.properties as VERSION_A/B/C/D; VERSION_D is versionCode.
    # This form is opt-in via the caller's version-file input, not a second
    # competing versionCode source in the same project.
    if all(_int(props.get(k)) is not None for k in ("VERSION_A", "VERSION_B", "VERSION_C", "VERSION_D")):
        return int(props["VERSION_D"]), [int(props[k]) for k in ("VERSION_A", "VERSION_B", "VERSION_C", "VERSION_D")]
    code = _int(props.get("versionCode")) or 0
    name = props.get("versionName", "").strip()
    fields = [_int(part) for part in name.split(".")] if name else []
    if not fields or any(field is None for field in fields):
        fields = [
            _int(props.get("versionMajor")) or 0,
            _int(props.get("versionMinor")) or 0,
            _int(props.get("versionPatch")) or 0,
            _int(props.get("versionBuild")) or 0,
        ]
    return code, [int(field) for field in fields]


def next_pair(props: dict[str, str], play_highest: int) -> tuple[int, str]:
    """Advance patch and build in external project version state.
    versionCode stays independent: max(recorded, Play) + 1.
    Ordinary Android publishers use the canonical contract's versionName.
    """
    code, fields = recorded_pair(props)
    if all(_int(props.get(k)) is not None for k in ("VERSION_A", "VERSION_B", "VERSION_C", "VERSION_D")):
        # QuicLoc's Gradle release task increments VERSION_C and VERSION_D
        # once per build. If Play has a higher code, seed VERSION_D to one
        # below the resolved code before executing that Gradle task.
        return max(code, play_highest) + 1, (
            f"{fields[0]}.{fields[1]}.{fields[2] + 1}.{max(code, play_highest) + 1}"
        )
    recorded = (fields + [0, 0, 0, 0])[:4]
    major = _int(props.get("versionMajor"))
    minor = _int(props.get("versionMinor"))
    patch = _int(props.get("versionPatch"))
    source_line = (recorded[0] if major is None else major, recorded[1] if minor is None else minor)
    old_line = tuple(recorded[:2])
    line = max(old_line, source_line)
    previous_minor = _int(props.get("versionMinorLast"))
    reset = line > old_line or (previous_minor is not None and previous_minor < line[1] and source_line == line)
    next_patch = 0 if reset else max(recorded[2], (patch or 0) if source_line == line else 0) + 1
    build = max(recorded[3], _int(props.get("versionBuild")) or 0) + 1
    return max(code, play_highest) + 1, f"{line[0]}.{line[1]}.{next_patch}.{build}"


def render_recorded(text: str, code: int, name: str = "") -> str:
    """Set versionCode and, when a name is given, versionName and versionBuild (the name's last
    field); keep every other line. A recorded versionCode is never lowered."""
    props = parse_properties(text)
    if all(_int(props.get(k)) is not None for k in ("VERSION_A", "VERSION_B", "VERSION_C", "VERSION_D")):
        current = int(props["VERSION_D"])
        updates = {"VERSION_D": str(max(code, current))}
        if name and code >= current:
            parts = name.split(".")
            if len(parts) != 4 or any(_int(part) is None for part in parts):
                raise ValueError("expected four-part versionName for VERSION_A/B/C/D")
            updates["VERSION_C"] = parts[2]
        out = []
        seen = set()
        for line in text.splitlines():
            match = PROPERTY_RE.match(line)
            key = match.group(1) if match and not line.lstrip().startswith(("#", "!")) else None
            if key in updates:
                if key not in seen:
                    out.append(f"{key}={updates[key]}")
                    seen.add(key)
            else:
                out.append(line)
        out.extend(f"{key}={value}" for key, value in updates.items() if key not in seen)
        return "\n".join(out) + "\n"
    current = _int(props.get("versionCode")) or 0
    updates = {"versionCode": str(max(code, current))}
    if name and code >= current:
        parts = name.split(".")
        if len(parts) != 4 or any(_int(part) is None or int(part) < 0 for part in parts):
            raise ValueError("expected four-part versionName")
        # Never roll back a newer public allocation, even if a late publisher has a higher code.
        _, fields = recorded_pair(props)
        current_build = max(fields[3] if len(fields) >= 4 else 0, _int(props.get("versionBuild")) or 0)
        if int(parts[3]) >= current_build:
            updates.update({"versionName": name, "versionBuild": parts[3]})
            for key, part in zip(("versionMajor", "versionMinor", "versionPatch", "versionMinorLast"), (*parts[:3], parts[1])):
                if key in props:
                    updates[key] = part
    out: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        match = PROPERTY_RE.match(line)
        key = match.group(1) if match and not line.lstrip().startswith(("#", "!")) else None
        if key in updates:
            if key not in seen:
                out.append(f"{key}={updates[key]}")
                seen.add(key)
            continue
        out.append(line)
    out.extend(f"{key}={value}" for key, value in updates.items() if key not in seen)
    return "\n".join(out) + "\n"


def play_highest_code(service_account_json: str, package_name: str) -> int:
    """Highest versionCode Play has ever accepted for the package: every uploaded bundle and APK,
    and every release on every track whatever its status."""
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    credentials = service_account.Credentials.from_service_account_info(
        json.loads(service_account_json),
        scopes=["https://www.googleapis.com/auth/androidpublisher"],
    )
    from googleapiclient.errors import HttpError

    edits = build("androidpublisher", "v3", credentials=credentials, cache_discovery=False).edits()

    def edit_was_deleted(exc: HttpError) -> bool:
        # Play keeps one open edit per app: another run of the same app (its Play publish, or a
        # GitHub release resolving its own code) opening an edit deletes this one mid-read.
        return exc.resp.status == 400 and b"Edit has been deleted" in (exc.content or b"")

    for attempt in range(1, 6):
        try:
            edit_id = edits.insert(packageName=package_name, body={}).execute(num_retries=3)["id"]
        except HttpError as exc:
            # Only "Play has never seen this package" means no code was ever accepted. Every other
            # error propagates: guessing a code here is how apps fell off their sequence.
            if exc.resp.status == 404:
                return 0
            raise
        codes: list[int] = []
        try:
            for bundle in edits.bundles().list(packageName=package_name, editId=edit_id).execute(num_retries=3).get("bundles", []):
                codes.append(int(bundle["versionCode"]))
            for apk in edits.apks().list(packageName=package_name, editId=edit_id).execute(num_retries=3).get("apks", []):
                codes.append(int(apk["versionCode"]))
            for track in edits.tracks().list(packageName=package_name, editId=edit_id).execute(num_retries=3).get("tracks", []):
                for release in track.get("releases", []):
                    codes.extend(int(code) for code in release.get("versionCodes", []))
        except HttpError as exc:
            if not edit_was_deleted(exc) or attempt == 5:
                raise
            print(f"Play edit was replaced by another run; re-reading (attempt {attempt + 1}/5)", file=sys.stderr)
            time.sleep(5 * attempt)
            continue
        try:
            edits.delete(packageName=package_name, editId=edit_id).execute(num_retries=3)
        except HttpError as exc:
            # A read-only edit someone else already replaced needs no cleanup.
            if not edit_was_deleted(exc):
                raise
        return max(codes, default=0)
    raise AssertionError("unreachable")


def _rate_limit_delay(headers: dict[str, str], attempt: int) -> int:
    lowered = {k.lower(): v for k, v in headers.items()}
    retry_after = lowered.get("retry-after")
    if retry_after:
        try:
            return max(1, min(int(retry_after), 60))
        except ValueError:
            pass
    if lowered.get("x-ratelimit-remaining") == "0":
        reset = lowered.get("x-ratelimit-reset")
        if reset:
            try:
                return max(1, min(int(reset) - int(time.time()) + 1, 60))
            except ValueError:
                pass
    return min(2 ** attempt, 30)


def _is_rate_limited(code: int, headers: dict[str, str], detail: str) -> bool:
    if code == 429:
        return True
    if code != 403:
        return False
    lowered = {k.lower(): v for k, v in headers.items()}
    return (
        lowered.get("retry-after") is not None
        or lowered.get("x-ratelimit-remaining") == "0"
        or bool(re.search(r"rate limit|secondary rate", detail, re.IGNORECASE))
    )


def github(method: str, url: str, token: str, body: dict | None = None) -> dict:
    payload = json.dumps(body).encode() if body is not None else None
    attempts = 4
    for attempt in range(attempts):
        request = urllib.request.Request(
            f"https://api.github.com{url}",
            method=method,
            data=payload,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "HereLiesAz-workflows-android-version",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace") if hasattr(exc, "read") else ""
            headers = dict(exc.headers or {})
            rate_limited = _is_rate_limited(exc.code, headers, detail)
            # Only retry GET on 5xx; a PUT that returns 5xx may already have landed.
            transient_get = method.upper() == "GET" and exc.code in (500, 502, 503, 504)
            if detail and exc.code != 404:
                print(
                    f"GitHub API {method} {url.split('?')[0]} failed ({exc.code}): {detail[:500]}",
                    file=sys.stderr,
                )
            if not (rate_limited or transient_get) or attempt == attempts - 1:
                raise
            time.sleep(_rate_limit_delay(headers, attempt) if rate_limited else min(2 ** attempt, 30))
        except (urllib.error.URLError, TimeoutError):
            if method.upper() != "GET" or attempt == attempts - 1:
                raise
            time.sleep(min(2 ** attempt, 8))
    raise AssertionError("unreachable")


def output(name: str, value: str) -> None:
    print(f"{name}={value}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
        handle.write(f"{name}={value}\n")


def main() -> int:
    mode = os.environ["MODE"]
    version_file = os.environ.get("VERSION_FILE") or "version.properties"
    if mode == "next":
        path = Path(version_file)
        props = parse_properties(path.read_text(encoding="utf-8")) if path.is_file() else {}
        play = 0
        if os.environ.get("PLAY_SERVICE_ACCOUNT_JSON"):
            package = os.environ.get("PACKAGE_NAME") or ""
            if not package:
                print("::error::package-name is required with service-account-json", file=sys.stderr)
                return 1
            play = play_highest_code(os.environ["PLAY_SERVICE_ACCOUNT_JSON"], package)
        recorded, _ = recorded_pair(props)
        code, name = next_pair(props, play)
        print(f"recorded versionCode={recorded}; highest on Play={play}")
        output("version_code", str(code))
        output("version_name", name)
        return 0
    if mode == "record":
        repository, branch, token = os.environ["RECORD_REPOSITORY"], os.environ["RECORD_BRANCH"], os.environ["GH_TOKEN"]
        code, name = int(os.environ["RECORD_CODE"]), os.environ["RECORD_NAME"]
        url = f"/repos/{repository}/contents/{version_file}"
        # Another release of the same build (Play and GitHub) or a version-contract commit may
        # land between read and write; the contents API then refuses the stale sha. Re-read.
        for attempt in range(1, 9):
            try:
                current = github("GET", f"{url}?ref={branch}", token)
                text, sha = base64.b64decode(current["content"]).decode("utf-8"), current["sha"]
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise
                text, sha = "", None
            rendered = render_recorded(text, code, name)
            if rendered == text:
                print(f"{repository}@{branch}:{version_file} already records versionCode {code} or higher")
                return 0
            body = {
                "message": f"chore(version): {name or 'versionCode'} ({code}) [skip ci]",
                "content": base64.b64encode(rendered.encode()).decode(),
                "branch": branch,
            }
            if sha:
                body["sha"] = sha
            try:
                github("PUT", url, token, body)
            except urllib.error.HTTPError as exc:
                if exc.code in (409, 422) and attempt < 8:
                    time.sleep(attempt * 2)
                    continue
                raise
            print(f"Recorded {name or 'versionCode'} ({code}) in {repository}@{branch}:{version_file}")
            return 0
        return 1
    print(f"::error::Unknown mode {mode}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
