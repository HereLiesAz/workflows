#!/usr/bin/env python3
"""Regression test for Azphalt's temporary Kotlin CodeQL compatibility profile."""

from pathlib import Path

from semantic_catalog import PURPOSE_PROFILES

AZPHALT_CODEQL_SOURCE = "264ea94dabf740a867036e7b2019817fa7687865414d719062d571a51cb9cee7"
profile = PURPOSE_PROFILES[AZPHALT_CODEQL_SOURCE]
workflow = Path(".github/workflows/codeql-scan.yml").read_text(encoding="utf-8")

assert profile["java_version"] == "21"
assert profile["disable_kotlin_extraction"] is True
assert "java-kotlin" in profile["languages"]
assert "CODEQL_EXTRACTOR_JAVA_AGENT_DISABLE_KOTLIN" in workflow
assert "disable_kotlin_extraction" in workflow
assert "Report Kotlin extraction limitation" in workflow
assert "Kotlin extraction is temporarily disabled for Azphalt" in workflow
assert "v4.39.7" in workflow
assert "tolerate_kotlin_version_too_new" not in workflow
assert "Validate tolerated CodeQL diagnostics" not in workflow

print("Validated Azphalt JDK 21 CodeQL profile and scoped Kotlin extractor disable.")
