#!/usr/bin/env python3
"""Regression: grouped releases publish flat, uniquely named assets.

2026-12: the Azphalt desktop jobs uploaded the whole `main-release/` directory, so the
macOS bundle's JRE (`AzphaltStorefront.app/Contents/runtime/.../limited/default_US_export.policy`
and `.../unlimited/default_US_export.policy`) reached `patch-grouped-release`, which refused the
two same-named files. The publisher's refusal is correct (release assets are flat); the fault was
the profile publishing bundle internals instead of the installers.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from semantic_catalog import PURPOSE_PROFILES

ROOT = Path(__file__).resolve().parents[1]
PUBLISH = ROOT / ".github/actions/minor-grouped-release/publish.py"
AZPHALT = "2150463fc5eba564d0d1a6069b40aef1f36333d8a30d0f2cd0ec8938000a802b"
INSTALLERS = {"deb", "dmg", "msi"}

# 1. The Azphalt desktop jobs publish installers only, never a bundle directory.
for entry in PURPOSE_PROFILES[AZPHALT]["matrix"]["include"]:
    if not entry["artifact_name"].startswith("desktop-"):
        continue
    for pattern in entry["artifact_path"].splitlines():
        assert pattern.rsplit(".", 1)[-1] in INSTALLERS, (
            f"{entry['artifact_name']}: {pattern!r} must select installer files, "
            "not a directory that carries the app bundle and its bundled runtime"
        )

# 2. The publisher still refuses two matched files that would share a release asset name.
with tempfile.TemporaryDirectory(prefix="grouped-asset-names-") as tmp:
    base = Path(tmp)
    for sub in ("limited", "unlimited"):
        d = base / "artifacts/app/runtime/policy" / sub
        d.mkdir(parents=True)
        (d / "default_US_export.policy").write_text(sub)
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "TARGET_REPOSITORY": "o/r",
        "TARGET_SHA": "a" * 40,
        "BUILD_VERSION": "0.25.41.87",
        "ASSET_GLOB": "artifacts/**/*",
        "TITLE_PREFIX": "T",
        "PRERELEASE": "false",
        "MAKE_LATEST": "true",
        "MIGRATE_LEGACY_BUILD_RELEASES": "false",
        "GROUP_LEVEL": "patch",
        "RUNNER_TEMP": str(base / "tmp"),
    }
    done = subprocess.run([sys.executable, str(PUBLISH)], cwd=base, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert done.returncode == 1, done.stdout
    assert "default_US_export-0.25.41.87.policy" in done.stdout, done.stdout
    assert "give them distinct names" in done.stdout, done.stdout

print("grouped release asset-name checks passed")
