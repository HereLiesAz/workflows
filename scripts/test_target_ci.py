#!/usr/bin/env python3
"""Target CI stays in its own repository and is listed for ci-status reporting."""
from __future__ import annotations

from generate_event_consumers import repository_entry
from semantic_catalog import purpose_profile_for_source, reviewed_override_for_source
from sync_repository_catalog import CI_VALIDATION_WORKFLOW, load_yaml, required_secrets, target_ci_reason

declared = load_yaml("""
name: Build
on: push
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: make test
      - uses: HereLiesAz/workflows/.github/actions/ci-report@cf53843a41468e943eaee3cc49a6508766f94353
""")
assert target_ci_reason(declared, None)

pr_validation = load_yaml("name: CI\non: [push, pull_request]\njobs: {t: {runs-on: x, steps: [{run: y}]}}\n")
assert target_ci_reason(pr_validation, CI_VALIDATION_WORKFLOW)
assert target_ci_reason(pr_validation, None) is None, "undeclared CI with no binding is left to the normal path"

experiment = load_yaml("name: Experiment\non: {push: {paths: [.run]}, workflow_dispatch: {}}\njobs: {t: {runs-on: x, steps: [{run: y}]}}\n")
assert target_ci_reason(experiment, CI_VALIDATION_WORKFLOW), "CI runs in its own repository whatever its triggers"

mention = load_yaml("name: Deploy\non: {push: {}}\njobs: {d: {runs-on: x, env: {NOTE: HereLiesAz/workflows/.github/actions/ci-report@cf53843a41468e943eaee3cc49a6508766f94353}, steps: [{run: y}]}}\n")
assert target_ci_reason(mention, None) is None, "a mention of ci-report outside `uses:` is not CI"

# The owner-approved exception: a reviewed source whose profile sets central_ci runs centrally, even though
# it still calls ci-report (aive's android-ci.yml and rust.yml are the two reviewed sources).
moved = load_yaml("""
name: Android CI
on: {push: {branches: [main]}, pull_request: {}}
jobs:
  t:
    runs-on: ubuntu-latest
    steps:
      - run: ./gradlew test
      - uses: HereLiesAz/workflows/.github/actions/ci-report@cf53843a41468e943eaee3cc49a6508766f94353
""")
assert target_ci_reason(moved, CI_VALIDATION_WORKFLOW, {"kind": "ci-matrix"}), "central_ci is opt-in per reviewed profile"
assert target_ci_reason(moved, CI_VALIDATION_WORKFLOW, {"kind": "ci-matrix", "central_ci": True}) is None
assert target_ci_reason(moved, None, {"central_ci": True}), "central_ci needs the ci-validation binding too"
for _hash in (
    "2f7350d3dcefaff348cdf107e321f2320b84af6d737bae3208b286930ce04d0b",
    "d2cabcbb053ecb592e8d5d21f49420f2c8ffad732ac431de067d9bd481f72544",
):
    assert reviewed_override_for_source(_hash) == CI_VALIDATION_WORKFLOW
    _profile = purpose_profile_for_source(_hash)
    assert _profile and _profile["kind"] == "ci-matrix" and _profile["central_ci"] is True
    for _leg in _profile["matrix"]["include"]:
        assert _leg["name"] and _leg["command"], _leg
        assert set(_leg) <= {
            "name", "events", "skip_draft", "os", "timeout_minutes", "working_directory", "java_version", "rust",
            "rust_toolchain", "rust_components", "rust_targets", "rust_cache_workspaces", "cargo_ndk", "gradle",
            "github_packages", "cache_path", "cache_key", "cache_path_2", "cache_key_2", "pre_command", "command",
            "optional_command", "report_path", "retention_days", "failure_issue_title",
        }, f"unknown ci-matrix leg field in {_leg['name']}"

assert required_secrets("${{ secrets.GOOGLE_SERVICES }} ${{ secrets.GITHUB_TOKEN }} ${{secrets.A}}") == ["A", "GOOGLE_SERVICES"]

manifest = {
    "repository": {"id": 7, "full_name": "HereLiesAz/seven"},
    "workflows": {
        ".github/workflows/ci.yml": {"status": "local", "ci": True, "name": "CI"},
        ".github/workflows/pages.yml": {"status": "local", "name": "Pages"},
    },
}
key, entry = repository_entry(manifest, lambda _: "")
assert key == "7"
assert entry["ci"] == [{"path": ".github/workflows/ci.yml", "name": "CI"}]
assert "ci" not in repository_entry({"repository": {"id": 8}, "workflows": {}}, lambda _: "")[1]
print("target CI tests passed")

# No active registry binding may run pull-request CI centrally: a re-sync moves it to the target.
import glob as _glob
import json as _json
from sync_repository_catalog import _trigger_names as _triggers

for _manifest in sorted(_glob.glob("registry/*/manifest.json")):
    _workflows = _json.load(open(_manifest)).get("workflows") or {}
    for _path, _entry in _workflows.items():
        if _entry.get("status") != "active" or CI_VALIDATION_WORKFLOW not in _json.dumps(_entry):
            continue
        if (purpose_profile_for_source(str(_entry.get("source_sha256") or "")) or {}).get("central_ci") is True:
            continue  # moved to this repository by the owner; see PURPOSE_PROFILES
        _doc = load_yaml(open(_entry["registry_source"]).read())
        assert "pull_request" not in _triggers(_doc.get("on", _doc.get(True))), (
            f"{_manifest} {_path}: pull-request CI is still bound to {CI_VALIDATION_WORKFLOW}; re-sync the repository"
        )

stub = load_yaml("name: Training\non: {push: {}, workflow_dispatch: {}}\njobs: {k: {runs-on: x, steps: [{run: echo stub}]}}\n")
assert target_ci_reason(stub, CI_VALIDATION_WORKFLOW, {"kind": "kaggle"}) is None, "Kaggle remote compute stays central"
assert target_ci_reason(stub, CI_VALIDATION_WORKFLOW, {"kind": "python"}), "other validation runs in the target repository"

# Central-only repositories (policy/workflow-policy.json central_only_repositories): no ci-report exception.
from sync_repository_catalog import central_only_repository, CENTRAL_ONLY_MESSAGE

assert central_only_repository(1031039591, None) and central_only_repository(None, "hereliesaz/AIVE")
assert not central_only_repository(1, "HereLiesAz/other"), "every other repository keeps the CI exception"
assert target_ci_reason(declared, None, None, True) is None, "ci-report does not make a central-only workflow local"
assert target_ci_reason(declared, None, None, False), "default behaviour unchanged"
assert target_ci_reason(experiment, CI_VALIDATION_WORKFLOW, None, True) is None
assert target_ci_reason(moved, CI_VALIDATION_WORKFLOW, {"kind": "ci-matrix", "central_ci": True}, True) is None
assert "HereLiesAz/workflows" in CENTRAL_ONLY_MESSAGE

import sync_repository
import sync_repository_catalog as _core


class _Gh:
    def __init__(self, files):
        self.files = files

    def contents(self, repository, path):
        return [{"path": p, "type": "file", "sha": "x"} for p in self.files]

    def get_file(self, repository, path, ref=None):
        return self.files[path], "sha"


_calls = "name: CI\non: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: HereLiesAz/workflows/.github/actions/ci-report@cf53843a41468e943eaee3cc49a6508766f94353\n"
_new = ".github/workflows/new.yml"
sync_repository._enforce_new_workflow_submission_policy(_Gh({_new: _calls}), "HereLiesAz/other", {"workflows": {}}, 7)  # admitted as CI
for _repo, _id in (("HereLiesAz/aive", 1031039591),):
    try:
        sync_repository._enforce_new_workflow_submission_policy(_Gh({_new: _calls}), _repo, {"workflows": {}}, _id)
    except RuntimeError as exc:
        assert "central-only" in str(exc) and _new in str(exc)
    else:
        raise AssertionError("new ci-report workflow must be rejected in a central-only repository")
# A registered workflow edited in the target is rejected; the unedited registered source is not.
_reg = {"workflows": {_new: {"source_sha256": _core.sha256_text(_calls)}}}
sync_repository._enforce_new_workflow_submission_policy(_Gh({_new: _calls}), "HereLiesAz/aive", _reg, 1031039591)
try:
    sync_repository._enforce_new_workflow_submission_policy(_Gh({_new: _calls + "# edit\n"}), "HereLiesAz/aive", _reg, 1031039591)
except RuntimeError as exc:
    assert "HereLiesAz/workflows" in str(exc)
else:
    raise AssertionError("edited registered CI must be rejected in a central-only repository")
print("target CI checks passed")
