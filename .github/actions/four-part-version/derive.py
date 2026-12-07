#!/usr/bin/env python3
from __future__ import annotations

import os
import re
from pathlib import Path


def fail(message: str) -> None:
    print(f"::error::{message}", flush=True)
    raise SystemExit(1)


source = os.environ.get("SOURCE_VERSION", "").strip()
source_file = os.environ.get("SOURCE_VERSION_FILE", "").strip()
source_key = os.environ.get("SOURCE_VERSION_KEY", "").strip()
build_number = os.environ.get("BUILD_NUMBER", "").strip()
prerelease_major_max = os.environ.get("PRERELEASE_MAJOR_MAX", "0").strip()
environment_variable = os.environ.get("ENVIRONMENT_VARIABLE", "").strip()

if not source:
    if not source_file or not source_key:
        fail("Provide source-version or both source-version-file and source-version-key")
    path = Path(source_file)
    if not path.is_file():
        fail(f"Version source file does not exist: {source_file}")
    # java.util.Properties (what Gradle reads) keeps the LAST of a duplicated key, so the version
    # released must be the last one too, not the first.
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == source_key:
            source = value.strip()
    if not source:
        fail(f"Version key {source_key!r} not found in {source_file}")

# MAJOR.MINOR.PATCH are kept as written, so they must be canonical integers: 01.02.03.0 would
# otherwise be released and tagged as 1.2.3.<build> while the application says 01.02.03.<build>.
# The source BUILD is replaced by build-number and may be anything numeric.
COMPONENT = r"(0|[1-9]\d*)"
match = re.fullmatch(r"\.".join([COMPONENT] * 3) + r"\.(\d+)", source)
if not match:
    fail(
        "Source version must be MAJOR.MINOR.PATCH.BUILD with no leading zeros "
        f"in MAJOR, MINOR or PATCH (got {source!r})"
    )

if not re.fullmatch(r"0|[1-9]\d*", build_number):
    fail("build-number must be a non-negative integer with no leading zeros")
if not re.fullmatch(r"\d+", prerelease_major_max):
    fail("prerelease-major-max must be a non-negative integer")
if environment_variable and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", environment_variable):
    fail("environment-variable must be a valid environment variable name")

major, minor, patch, _ = (int(item) for item in match.groups())
version = f"{major}.{minor}.{patch}.{int(build_number)}"
minor_version = f"{major}.{minor}"
prerelease = major <= int(prerelease_major_max)

output = Path(os.environ["GITHUB_OUTPUT"])
with output.open("a", encoding="utf-8") as handle:
    handle.write(f"version={version}\n")
    handle.write(f"minor-version={minor_version}\n")
    handle.write(f"prerelease={'true' if prerelease else 'false'}\n")

if environment_variable:
    env_file = Path(os.environ["GITHUB_ENV"])
    with env_file.open("a", encoding="utf-8") as handle:
        handle.write(f"{environment_variable}={version}\n")
