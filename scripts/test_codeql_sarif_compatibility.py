#!/usr/bin/env python3
"""Regression tests for the narrowly-scoped Kotlin CodeQL compatibility exception."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from check_codeql_sarif_compatibility import (
    ALLOWED_NOTIFICATION_ID,
    validate_sarif_directory,
)
from semantic_catalog import PURPOSE_PROFILES

AZPHALT_CODEQL_SOURCE = "264ea94dabf740a867036e7b2019817fa7687865414d719062d571a51cb9cee7"


def write_sarif(directory: Path, notifications: list[dict[str, object]]) -> None:
    document = {
        "version": "2.1.0",
        "runs": [
            {
                "invocations": [
                    {"toolExecutionNotifications": notifications}
                ]
            }
        ],
    }
    (directory / "results.sarif").write_text(json.dumps(document), encoding="utf-8")


def expect_value_error(action, expected: str) -> None:
    try:
        action()
    except ValueError as exc:
        assert expected in str(exc), str(exc)
    else:
        raise AssertionError(f"Expected ValueError containing {expected!r}")


with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    write_sarif(
        directory,
        [
            {
                "level": "error",
                "descriptor": {"id": ALLOWED_NOTIFICATION_ID},
                "message": {"text": "Kotlin 2.5.0 is newer than the supported extractor."},
            },
            {
                "level": "warning",
                "descriptor": {"id": "java/extractor-agent/other-warning"},
                "message": {"text": "A non-fatal warning."},
            },
        ],
    )
    tolerated = validate_sarif_directory(directory)
    assert len(tolerated) == 1
    assert "Kotlin 2.5.0" in tolerated[0]

with tempfile.TemporaryDirectory() as temp:
    directory = Path(temp)
    write_sarif(
        directory,
        [
            {
                "level": "error",
                "descriptor": {"id": ALLOWED_NOTIFICATION_ID},
                "message": {"text": "Known Kotlin compatibility diagnostic."},
            },
            {
                "level": "error",
                "descriptor": {"id": "java/extractor-agent/unexpected"},
                "message": {"text": "A real extractor failure."},
            },
        ],
    )
    expect_value_error(
        lambda: validate_sarif_directory(directory),
        "Unexpected CodeQL error notification",
    )

with tempfile.TemporaryDirectory() as temp:
    expect_value_error(
        lambda: validate_sarif_directory(Path(temp)),
        "No SARIF files produced",
    )

profile = PURPOSE_PROFILES[AZPHALT_CODEQL_SOURCE]
assert profile["java_version"] == "21"
assert profile["tolerate_kotlin_version_too_new"] is True
assert "java-kotlin" in profile["languages"]

print("Validated the narrow Kotlin-version exception and Azphalt JDK 21 CodeQL profile.")
