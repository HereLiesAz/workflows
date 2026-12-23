#!/usr/bin/env python3
from __future__ import annotations

from sync_repository import sync_repository


class PrivateRepositoryGitHub:
    def __init__(self, private=True, archived=False, owner_id=103241502) -> None:
        self.calls: list[tuple[str, str]] = []
        self.private = private
        self.archived = archived
        self.owner_id = owner_id

    def repo(self, repository: str) -> dict:
        self.calls.append(("repo", repository))
        return {
            "id": 999999999,
            "full_name": repository,
            "default_branch": "main",
            "private": self.private,
            "archived": self.archived,
            "owner": {"id": self.owner_id, "login": "HereLiesAz"},
        }

    def __getattr__(self, name: str):
        raise AssertionError(
            f"private repository exclusion failed before unexpected GitHub call: {name}"
        )


gh = PrivateRepositoryGitHub()
repository = "HereLiesAz/private-fixture"

try:
    sync_repository(gh, repository, worker_url="", dry_run=True)
except RuntimeError as exc:
    message = str(exc)
    assert "private repositories are excluded from central sync" in message, message
else:
    raise AssertionError("private repository was accepted by central sync")

assert gh.calls == [("repo", repository)], gh.calls
print("private repository exclusion regression test passed")

for dry_run in (False, True):
    gh = PrivateRepositoryGitHub(private=False, archived=True)
    repository = "HereLiesAz/archived-fixture"
    result = sync_repository(gh, repository, worker_url="https://example.invalid", dry_run=dry_run)
    assert result["status"] == "archived" and not result["changed"] and result["paths"] == [], result
    assert gh.calls == [("repo", repository)], gh.calls

gh = PrivateRepositoryGitHub(private=False, archived=True, owner_id=123)
try:
    sync_repository(gh, "OtherOwner/archived-fixture", worker_url="", dry_run=False)
except RuntimeError as exc:
    assert "not owned" in str(exc), exc
else:
    raise AssertionError("an archived repository outside the owner was accepted")
print("archived repository read-only regression test passed")

# Exercise the actual registration loop: an inaccessible repo fails the aggregate run, but
# a later eligible repo is still synced. Dry-run must not request an OIDC token or register.
import json
import os
import subprocess
import tempfile
from pathlib import Path
from sync_repository_catalog import load_yaml

root = Path(__file__).resolve().parents[1]
workflow = load_yaml((root / ".github/workflows/sync-repository-manual.yml").read_text())
registration = next(step["run"] for step in workflow["jobs"]["sync"]["steps"] if step.get("name") == "Register webhooks and sync")
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    binary = work / "bin"
    binary.mkdir()
    (binary / "gh").write_text("""#!/bin/bash
if [[ "$2" == repos/HereLiesAz/missing ]]; then
  echo 'gh: Not Found (HTTP 404)' >&2
  exit 1
fi
if [[ "$2" == repos/HereLiesAz/archived ]]; then
  echo '{"id":1235,"archived":true,"private":false,"owner":{"id":103241502,"login":"HereLiesAz"}}'
else
  echo '{"id":1234,"archived":false,"private":false,"owner":{"id":103241502,"login":"HereLiesAz"}}'
fi
""")
    (binary / "curl").write_text("#!/bin/bash\necho unexpected-network >&2\nexit 91\n")
    (binary / "python").write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "$TRACE"\n')
    for stub in binary.iterdir():
        stub.chmod(0o755)
    env = dict(os.environ, PATH=str(binary) + ":" + os.environ["PATH"],
               TARGETS=json.dumps(["HereLiesAz/missing", "HereLiesAz/archived", "HereLiesAz/available"]),
               DRY_RUN="true", INPUT_REPOSITORY="", WORKER_URL="https://example.invalid",
               RUNNER_TEMP=temp, GITHUB_STEP_SUMMARY=str(work / "summary"), TRACE=str(work / "trace"))
    proc = subprocess.run(["bash", "-c", registration], cwd=work, env=env, capture_output=True, text=True)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    summary = (work / "summary").read_text()
    assert "missing: repository unavailable" in summary and "✅ HereLiesAz/available" in summary, summary
    assert "Archived (read-only): HereLiesAz/archived" in summary, summary
    trace = (work / "trace").read_text()
    assert "available" in trace and "missing" not in trace and "archived" not in trace, trace
    assert "unexpected-network" not in proc.stderr, proc.stderr
print("registration failure isolation regression test passed")

# Run actual account-wide discovery and shard shell steps against fixture repositories.
# New records must retain their registration state, and archived targets must not register.
bulk = load_yaml((root / ".github/workflows/sync-all-repositories.yml").read_text())
discover = next(step["run"] for step in bulk["jobs"]["discover"]["steps"] if step.get("name") == "Discover all public repositories")
shard = next(step["run"] for step in bulk["jobs"]["sync"]["steps"] if step.get("name") == "Synchronize repository shard")
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    binary = work / "bin"
    binary.mkdir()
    manifest = work / "registry" / "2345" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"repository":{"id":2345,"full_name":"HereLiesAz/registered-archived"}}')
    (binary / "gh").write_text('''#!/bin/bash
case "$2" in
  repos/HereLiesAz/new-archived) echo '{"id":3456,"archived":true,"private":false,"owner":{"id":103241502,"login":"HereLiesAz"}}' ;;
  repos/HereLiesAz/new-active) echo '{"id":4567,"archived":false,"private":false,"owner":{"id":103241502,"login":"HereLiesAz"}}' ;;
  repos/HereLiesAz/renamed-self-managed) echo '{"id":1452456930,"archived":false,"private":false,"owner":{"id":103241502,"login":"HereLiesAz"}}' ;;
  *) exit 91 ;;
esac
''')
    (binary / "curl").write_text('''#!/bin/bash
case "$*" in
  *https://example.invalid/repositories) echo '{"ok":true,"repositories":["HereLiesAz/new-archived","HereLiesAz/new-active","HereLiesAz/renamed-self-managed"],"pages_scanned":1}' ;;
  *https://issuer.example.invalid*) echo '{"value":"fixture-oidc"}' ;;
  *https://example.invalid/register*)
    [[ "$*" == *HereLiesAz/new-active* && "$*" == *'"repository_id":"4567"'* && "$*" != *archived* ]] || exit 92
    echo register-new-active >> "$TRACE"
    echo '{"repository_id":4567}' ;;
  *) exit 93 ;;
esac
''')
    (binary / "python").write_text('''#!/bin/bash
set -eu
shift
while [[ $# -gt 0 ]]; do
  case "$1" in
    --repository) repo="$2"; shift 2 ;;
    --json-output) out="$2"; shift 2 ;;
    *) shift ;;
  esac
done
echo "sync-$repo" >> "$TRACE"
case "$repo" in
  HereLiesAz/registered-archived) echo '{"status":"archived"}' > "$out" ;;
  HereLiesAz/new-active) echo '{"status":"synced"}' > "$out" ;;
  *) exit 94 ;;
esac
''')
    for stub in binary.iterdir():
        stub.chmod(0o755)
    env = dict(os.environ, PATH=str(binary) + ":" + os.environ["PATH"],
               GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_OUTPUT=str(work / "output"),
               WORKER_URL="https://example.invalid", RUNNER_TEMP=temp, GITHUB_STEP_SUMMARY=str(work / "summary"),
               TRACE=str(work / "trace"), ACTIONS_ID_TOKEN_REQUEST_TOKEN="fixture-request",
               ACTIONS_ID_TOKEN_REQUEST_URL="https://issuer.example.invalid/token?api-version=2")
    proc = subprocess.run(["bash", "-c", discover], cwd=work, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    records = next(line.split("=", 1)[1] for line in (work / "output").read_text().splitlines() if line.startswith("repositories="))
    env.update(REPOSITORIES=records, SHARD="0", SHARD_COUNT="1", READMES_ONLY="false")
    proc = subprocess.run(["bash", "-c", shard], cwd=work, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    trace = (work / "trace").read_text().splitlines()
    assert trace == ["register-new-active", "sync-HereLiesAz/new-active", "sync-HereLiesAz/registered-archived"], trace
    report = {row["repository"]: row for row in map(json.loads, (work / "shard-report-0.jsonl").read_text().splitlines())}
    assert report["HereLiesAz/new-archived"]["detail"] == "archived", report
    assert report["HereLiesAz/registered-archived"]["detail"] == "archived", report
    assert report["HereLiesAz/renamed-self-managed"]["detail"] == "self-managed", report
    assert report["HereLiesAz/new-active"]["status"] == "success", report
print("bulk discovery and archive exclusion regression test passed")
