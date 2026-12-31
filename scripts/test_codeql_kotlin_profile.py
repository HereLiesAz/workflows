#!/usr/bin/env python3
"""Regression test for Azphalt's temporary Kotlin CodeQL compatibility profile."""

from pathlib import Path

from semantic_catalog import PURPOSE_PROFILES

AZPHALT_CODEQL_SOURCE = "264ea94dabf740a867036e7b2019817fa7687865414d719062d571a51cb9cee7"
profile = PURPOSE_PROFILES[AZPHALT_CODEQL_SOURCE]
workflow = Path(".github/workflows/codeql-scan.yml").read_text(encoding="utf-8")

assert profile["java_version"] == "21"
assert profile["languages"] == ["actions", "javascript-typescript"]
assert profile["skip_kotlin_scan"] is True
assert "Kotlin 2.5.0" in profile["kotlin_skip_reason"]
assert "disable_kotlin_extraction" not in profile
assert "v4.39.7" in workflow

print("WARNING: Azphalt Kotlin source analysis is temporarily skipped; Actions and JavaScript/TypeScript scans remain enabled.")
