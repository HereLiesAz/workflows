#!/usr/bin/env python3
"""Run the real resolve-android-mapping script against synthetic build trees and bundles."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / ".github/actions/resolve-android-mapping/resolve.sh"
EMBEDDED = "BUNDLE-METADATA/com.android.tools.build.obfuscation/proguard.map"


def resolve(root: Path, aab: Path, mapping_file: str = "") -> subprocess.CompletedProcess:
    temp = root / "tmp"
    temp.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "AAB_PATH": str(aab),
        "MAPPING_FILE": mapping_file,
        "RUNNER_TEMP": str(temp),
        "GITHUB_ENV": str(root / "env"),
        "GITHUB_OUTPUT": str(root / "out"),
    }
    return subprocess.run(["bash", str(SCRIPT)], cwd=root, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)


class ResolveAndroidMappingTest(unittest.TestCase):
    def tree(self, root: Path, embedded: bool, extra_entries: int = 0, embedded_first: bool = True) -> Path:
        for variant in ("debug", "release"):
            path = root / "app/build/outputs/mapping" / variant / "mapping.txt"
            path.parent.mkdir(parents=True)
            path.write_text(f"{variant}map\n")
        aab = root / "elsewhere/app.aab"
        aab.parent.mkdir()
        with zipfile.ZipFile(aab, "w") as bundle:
            def add_embedded():
                if embedded:
                    bundle.writestr(EMBEDDED, "embeddedmap\n")
            if embedded_first:
                add_embedded()
            for index in range(extra_entries):
                bundle.writestr(f"base/dex/entry-{index:06d}-{'x' * 40}", "")
            if not embedded_first:
                add_embedded()
        return aab

    def test_embedded_map_outranks_an_arbitrary_build_output(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            aab = self.tree(root, embedded=True)
            result = resolve(root, aab)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "tmp/mapping.txt").read_text(), "embeddedmap\n")

    def test_a_large_listing_with_an_early_match_is_still_found(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            aab = self.tree(root, embedded=True, extra_entries=30000)
            for _ in range(3):  # SIGPIPE timing is racy: repeat
                result = resolve(root, aab)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((root / "tmp/mapping.txt").read_text(), "embeddedmap\n")

    def test_falls_back_to_a_build_output_without_an_embedded_map(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            aab = self.tree(root, embedded=False)
            result = resolve(root, aab)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "tmp/mapping.txt").read_text(), "debugmap\n")

    def test_fails_when_no_mapping_exists(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            aab = root / "app.aab"
            with zipfile.ZipFile(aab, "w") as bundle:
                bundle.writestr("base/x", "")
            self.assertNotEqual(resolve(root, aab).returncode, 0)


if __name__ == "__main__":
    unittest.main()
