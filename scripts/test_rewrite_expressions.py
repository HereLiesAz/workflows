"""Regression: the target-workflow rewriter changes inputs./vars. references, never file names."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_repository  # noqa: E402,F401  (installs its rewriter on the catalog module)
import sync_repository_catalog as core  # noqa: E402


def expect(actual, wanted):
    assert actual == wanted, f"{actual!r} != {wanted!r}"


for rewrite in (core.rewrite_run_string, core.rewrite_expression_string):
    expect(rewrite("cat config/inputs.json"), "cat config/inputs.json")
    expect(rewrite("node scripts/vars.js"), "node scripts/vars.js")
    expect(rewrite("node ./vars.js ../inputs.txt"), "node ./vars.js ../inputs.txt")
    expect(rewrite("${{ inputs.mode }}"), "${{ fromJSON(inputs.target_inputs_json).mode }}")
    expect(rewrite("${{ vars.FLAG }}"), "${{ fromJSON(inputs.target_vars_json).FLAG }}")
    expect(rewrite("inputs.mode == 'x'"), "fromJSON(inputs.target_inputs_json).mode == 'x'")
    expect(rewrite("${{ github.event.inputs.mode }}"), "${{ fromJSON(inputs.target_event_json).inputs.mode }}")
print("rewrite expressions regression test passed")
