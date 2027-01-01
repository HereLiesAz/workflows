#!/usr/bin/env python3
"""Regression test for the GraffitiXR CPU smoke checkpoint hand-off."""

import json
from pathlib import Path

from semantic_catalog import purpose_profile_for_source

root = Path(__file__).resolve().parents[1]
manifest = json.loads((root / "registry/936307432/manifest.json").read_text(encoding="utf-8"))
entry = manifest["workflows"][".github/workflows/distortion-head-smoke.yml"]
source = (root / entry["registry_source"]).read_text(encoding="utf-8")

assert "torch==2.9.1+cpu" in source
assert "onnxscript>=0.3.2,<0.6" in source
assert '--head "$RUNNER_TEMP/distortion-head/head_last.pth"' in source
assert "head_best.pth" not in source
assert "Upload smoke-test model" in source
assert "if-no-files-found: error" in source

profile = purpose_profile_for_source(entry["source_sha256"])
assert profile is not None
smoke_leg = profile["matrix"]["include"][0]
assert "ml_dtypes>=0.5.3" in smoke_leg["pre_command"]
assert "float4_e2m1fn" in smoke_leg["pre_command"]
assert "onnxscript>=0.3.2,<0.6" in smoke_leg["pre_command"]
assert "head_last.pth" in smoke_leg["command"]
assert "head_best.pth" not in smoke_leg["command"]

print("Validated GraffitiXR smoke source, ONNX dtype preflight, and guaranteed last checkpoint.")
