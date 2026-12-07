#!/usr/bin/env python3
"""Run the four-part-version action's derive.py against canonical and non-canonical sources."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

DERIVE = Path(__file__).resolve().parents[1] / ".github/actions/four-part-version/derive.py"


def derive(source: str, build: str = "7", prerelease_major_max: str = "0"):
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory) / "output"
        output.touch()
        env = {
            "PATH": os.environ.get("PATH", ""),
            "SOURCE_VERSION": source,
            "BUILD_NUMBER": build,
            "PRERELEASE_MAJOR_MAX": prerelease_major_max,
            "GITHUB_OUTPUT": str(output),
        }
        completed = subprocess.run([sys.executable, str(DERIVE)], env=env, text=True,
                                   capture_output=True)
        values = dict(line.split("=", 1) for line in output.read_text().splitlines())
        return completed.returncode, values, completed.stdout


code, values, _ = derive("1.2.3.0")
assert code == 0 and values == {"version": "1.2.3.7", "minor-version": "1.2", "prerelease": "false"}
code, values, _ = derive("0.10.0.0", build="0")
assert code == 0 and values["version"] == "0.10.0.0" and values["prerelease"] == "true"

# Leading zeros would be silently canonicalized, so the release identity would no longer
# match the version the application was built with. They are refused instead.
for source in ("01.02.03.0", "1.02.3.0", "1.2.03.0"):
    code, values, out = derive(source)
    assert code == 1 and not values and "no leading zeros" in out, (source, out)
# The source BUILD is replaced, so its spelling does not matter.
code, values, _ = derive("1.2.3.00")
assert code == 0 and values["version"] == "1.2.3.7"
code, values, out = derive("1.2.3.0", build="007")
assert code == 1 and not values, out

# A duplicated key resolves like java.util.Properties: the last one wins.
with tempfile.TemporaryDirectory() as directory:
    props = Path(directory) / "version.properties"
    props.write_text("versionName=1.0.0.0\n# comment\nversionName=2.5.6.0\n", encoding="utf-8")
    output = Path(directory) / "output"
    output.touch()
    env = {"PATH": os.environ.get("PATH", ""), "SOURCE_VERSION_FILE": str(props),
           "SOURCE_VERSION_KEY": "versionName", "BUILD_NUMBER": "9", "GITHUB_OUTPUT": str(output)}
    completed = subprocess.run([sys.executable, str(DERIVE)], env=env, text=True, capture_output=True)
    assert completed.returncode == 0, completed.stdout
    assert "version=2.5.6.9" in output.read_text().splitlines(), output.read_text()

print("four-part-version: canonical sources derive, leading zeros are refused.")
