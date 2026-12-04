#!/usr/bin/env python3
"""Shell commands in release-requests/*.json must reach printf with one backslash per escape.

A request file is JSON, and the workflow decodes its profile once
(`jq '.purpose_profile_json |= tojson'`, then `fromJSON(...)`) before running
`bash -c "$PRE_BUILD_COMMAND"`. So JSON `\\n` reaches the shell as `\n`, which
printf turns into a newline. One more level (JSON `\\\\n`) reaches printf as
`\\n` inside single quotes and writes a literal backslash-n: in $GITHUB_ENV
that puts two assignments on one line. Request files are one-shot (any edit
re-runs the release), so this check runs before one is merged.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMAND_KEYS = ("pre_build_command", "build_command", "test_command")


def printf_formats(command: str) -> list[str]:
    """Each printf format string in a shell command, after shell unquoting."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    tokens = list(lexer)
    return [tokens[i + 1] for i, token in enumerate(tokens[:-1]) if token == "printf"]


def escape_problems(command: str) -> list[str]:
    problems = []
    for fmt in printf_formats(command):
        # After unquoting, printf sees `\\` as an escaped backslash, so `\\n` prints `\n`.
        if "\\\\" in fmt:
            problems.append(f"printf format {fmt!r} has a doubled backslash; it prints a literal backslash")
    return problems


def request_commands(path: Path) -> dict[str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    profile = data.get("purpose_profile_json")
    if isinstance(profile, str):
        profile = json.loads(profile)
    if not isinstance(profile, dict):
        return {}
    return {key: profile[key] for key in COMMAND_KEYS if isinstance(profile.get(key), str)}


def github_env_written(command: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / "env"
        subprocess.run(
            ["bash", "-eo", "pipefail", "-c", command],
            env=dict(os.environ, GITHUB_ENV=str(env_file)),
            check=True,
        )
        return env_file.read_text(encoding="utf-8")


# The escaping a request should use, and the one the review described.
good_json = r'''{"purpose_profile_json": {"pre_build_command": "printf 'VERSION=%s\\nVERSION_BUILD=%s\\n' 3.0.1.7 7 >> \"$GITHUB_ENV\""}}'''
bad_json = r'''{"purpose_profile_json": {"pre_build_command": "printf 'VERSION=%s\\\\nVERSION_BUILD=%s\\\\n' 3.0.1.7 7 >> \"$GITHUB_ENV\""}}'''
with tempfile.TemporaryDirectory() as _tmp:
    good_path = Path(_tmp) / "good.json"
    bad_path = Path(_tmp) / "bad.json"
    good_path.write_text(good_json, encoding="utf-8")
    bad_path.write_text(bad_json, encoding="utf-8")
    good = request_commands(good_path)["pre_build_command"]
    bad = request_commands(bad_path)["pre_build_command"]
assert github_env_written(good) == "VERSION=3.0.1.7\nVERSION_BUILD=7\n", github_env_written(good)
assert github_env_written(bad) == "VERSION=3.0.1.7\\nVERSION_BUILD=7\\n", github_env_written(bad)
assert escape_problems(good) == [], escape_problems(good)
assert escape_problems(bad), "a doubled backslash in a printf format must be reported"
# Double quotes unquote `\\` to one backslash, so this is still a newline.
assert escape_problems('printf "a\\\\nb" >> "$GITHUB_ENV"') == []
assert escape_problems('printf "\\nversionCode=%s\\n" 1 >> version.properties; echo done') == []

failures = []
for request in sorted((ROOT / "release-requests").glob("*.json")):
    for key, command in request_commands(request).items():
        failures += [f"{request.relative_to(ROOT)} {key}: {problem}" for problem in escape_problems(command)]
assert not failures, "\n".join(failures)
print("release request escaping ok")
