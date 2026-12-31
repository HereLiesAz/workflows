#!/usr/bin/env python3
"""Regression test for the GraffitiXR CPU smoke checkpoint hand-off."""

from pathlib import Path

source = Path("registry/936307432/distortion-head-smoke-eba13149.source.yml").read_text(encoding="utf-8")

assert "torch==2.9.1+cpu" in source
assert '--head "$RUNNER_TEMP/distortion-head/head_last.pth"' in source
assert "head_best.pth" not in source
assert "Upload smoke-test model" in source
assert "if-no-files-found: error" in source

print("Validated GraffitiXR smoke exports the guaranteed last checkpoint.")
