#!/usr/bin/env python3
"""Independent scenarios for post-fix central Play checkout recovery."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

from replay_failed_play import recovery_candidate, failed_checkout_run, RECOVERY_CONTEXT_SUFFIX

NOW = datetime(2026, 10, 14, 3, 0, tzinfo=timezone.utc)
REPO = "HereLiesAz/CueDetat"
PATH = ".github/workflows/play_publish.yml"
FAILED_SHA = "f6da9939e5a3f65ef46eb06ae1d78b61ee1afea3"
HEAD_SHA = "4c6775e60ed0ba47b0ecea7eef659941e0ec7051"
URL = "https://github.com/HereLiesAz/workflows/actions/runs/38494133156"


class FakeGitHub:
    def __init__(self, *, changed=False, state="failure", failing_step="Checkout repository",
                 timestamp="2026-10-14T01:10:25Z", newer_status=None, replay_marker=None):
        self.changed = changed
        self.state = state
        self.failing_step = failing_step
        self.timestamp = timestamp
        self.newer_status = newer_status
        self.replay_marker = replay_marker
        self.statuses_by_sha = {}
        self.posted_statuses = []
        self.calls = []

    def json(self, method, path, body=None):
        self.calls.append((method, path))
        if method == "POST" and path.startswith(f"/repos/{REPO}/statuses/"):
            sha = path.rsplit("/", 1)[-1]
            status = {**body, "updated_at": NOW.isoformat().replace("+00:00", "Z")}
            self.statuses_by_sha.setdefault(sha, [])
            self.statuses_by_sha[sha] = [
                item for item in self.statuses_by_sha[sha]
                if item.get("context") != status.get("context")
            ] + [status]
            self.posted_statuses.append((sha, status))
            return None
        if path == f"/repos/{REPO}/commits?sha=main&per_page=15":
            return [
                {"sha": HEAD_SHA, "commit": {"message": "chore(version): 1.10.23.1 (patch) [skip ci]"}},
                {"sha": FAILED_SHA, "commit": {"message": "Merge pull request #283"}},
            ]
        if path == f"/repos/{REPO}/commits/{HEAD_SHA}/status":
            statuses = list(self.statuses_by_sha.get(HEAD_SHA, []))
            if self.newer_status is not None:
                statuses.append({"context": PATH, "state": self.newer_status})
            if self.replay_marker is not None:
                statuses.append(self.replay_marker)
            return {"statuses": statuses}
        if path == f"/repos/{REPO}/commits/{FAILED_SHA}/status":
            return {"statuses": list(self.statuses_by_sha.get(FAILED_SHA, [])) + [{
                "context": PATH, "state": self.state,
                "target_url": URL, "updated_at": self.timestamp,
            }]}
        if path == "/repos/HereLiesAz/workflows/actions/runs/38494133156":
            return {
                "conclusion": "failure",
                "path": ".github/workflows/android-play-release.yml",
            }
        if path == "/repos/HereLiesAz/workflows/actions/runs/38494133156/jobs?per_page=100":
            return {"jobs": [{
                "name": "build_and_publish", "conclusion": "failure",
                "steps": [{"name": self.failing_step, "conclusion": "failure"}],
            }]}
        raise AssertionError(f"Unexpected API request {method} {path}")


gh = FakeGitHub()
assert recovery_candidate(gh, gh, REPO, "main", PATH, NOW) == HEAD_SHA
for marker_state, marker_age, expected in (
    ("success", timedelta(days=1), None),
    ("pending", timedelta(minutes=20), None),
    ("success", timedelta(days=8), HEAD_SHA),
    ("pending", timedelta(hours=2), HEAD_SHA),
):
    marker = {
        "context": PATH + RECOVERY_CONTEXT_SUFFIX,
        "state": marker_state,
        "updated_at": (NOW - marker_age).isoformat().replace("+00:00", "Z"),
    }
    assert recovery_candidate(
        FakeGitHub(replay_marker=marker), FakeGitHub(), REPO, "main", PATH, NOW
    ) == expected

assert ("GET", f"/repos/{REPO}/commits/{FAILED_SHA}/status") in gh.calls
assert gh.calls[-1] == ("GET", "/repos/HereLiesAz/workflows/actions/runs/38494133156/jobs?per_page=100")

for state in ("success", "pending"):
    gh = FakeGitHub(state=state)
    assert recovery_candidate(gh, gh, REPO, "main", PATH, NOW) is None
    assert not any("/actions/runs/" in path for _, path in gh.calls)

for state in ("success", "pending"):
    gh = FakeGitHub(newer_status=state)
    assert recovery_candidate(gh, gh, REPO, "main", PATH, NOW) is None
    assert ("GET", f"/repos/{REPO}/commits/{FAILED_SHA}/status") not in gh.calls

gh = FakeGitHub(failing_step="Publish bundle to configured Play tracks")
assert recovery_candidate(gh, gh, REPO, "main", PATH, NOW) is None

gh = FakeGitHub(timestamp="2026-10-01T01:10:25Z")
assert recovery_candidate(gh, gh, REPO, "main", PATH, NOW) is None

gh = FakeGitHub()
assert not failed_checkout_run(gh, "https://github.com/attacker/workflows/actions/runs/38494133156")
assert not gh.calls

# A fresh code commit without status blocks recovery, rather than incorrectly
# releasing unverified content or a superseded revision.
class NewCode(FakeGitHub):
    def json(self, method, path, body=None):
        if path == f"/repos/{REPO}/commits?sha=main&per_page=15":
            return [{"sha": HEAD_SHA, "commit": {"message": "Change game logic"}},
                    {"sha": FAILED_SHA, "commit": {"message": "Previous failure"}}]
        return super().json(method, path, body)

assert recovery_candidate(NewCode(), FakeGitHub(), REPO, "main", PATH, NOW) is None
# A real registered, active source is the only route to a gateway retry. Check the
# complete dispatch payload instead of deriving it through the implementation.
import json
import tempfile
from pathlib import Path
import replay_failed_play as replay_module

class RegistryTarget(FakeGitHub):
    def json(self, method, path, body=None):
        if path == f"/repos/{REPO}":
            return {
                "id": 988574413, "private": False, "default_branch": "main",
                "owner": {"id": 103241502, "login": "HereLiesAz"},
            }
        return super().json(method, path, body)

class Central(RegistryTarget):
    def __init__(self):
        super().__init__()
        self.dispatched = []

    def json(self, method, path, body=None):
        if method == "POST":
            self.dispatched.append((path, body))
            return None
        return super().json(method, path, body)

with tempfile.TemporaryDirectory() as scratch:
    original_root = replay_module.ROOT
    try:
        replay_module.ROOT = Path(scratch)
        registry = replay_module.ROOT / "registry" / "988574413"
        registry.mkdir(parents=True)
        (registry / "source.yml").write_text(
            "on:\\n  push:\\n    branches: 'main'\\n".replace("\\n", "\n"),
            encoding="utf-8",
        )
        (registry / "manifest.json").write_text(json.dumps({
            "repository": {
                "owner_id": 103241502, "owner_login": "HereLiesAz",
                "full_name": REPO, "id": 988574413,
            },
            "workflows": {PATH: {
                "status": "active",
                "central_workflow": ".github/workflows/android-play-release.yml",
                "registry_source": "registry/988574413/source.yml",
            }},
        }), encoding="utf-8")
        central = Central()
        target = RegistryTarget()
        recovery_url = "https://github.com/HereLiesAz/workflows/actions/runs/555"
        results = replay_module.replay(target, central, NOW, recovery_url)
        assert results == [{"repository": REPO, "source": PATH, "sha": HEAD_SHA}]
        assert central.dispatched == [(
            "/repos/HereLiesAz/workflows/actions/workflows/gateway.yml/dispatches",
            {
                "ref": "main",
                "inputs": {
                    "repository": REPO, "source_workflow_path": PATH,
                    "target_ref": HEAD_SHA, "inputs_json": '{"dry_run":false}',
                },
            },
        )]
        assert [status["state"] for _, status in target.posted_statuses] == ["pending", "success"]
        assert all(
            status["context"] == PATH + RECOVERY_CONTEXT_SUFFIX
            and status["target_url"] == recovery_url
            for _, status in target.posted_statuses
        )
        # A second publisher repair cannot redispatch the same failed checkout.
        assert replay_module.replay(target, central, NOW, recovery_url) == []
        assert len(central.dispatched) == 1

        # An already-successful release must never dispatch a new Play upload.
        central = Central()
        assert replay_module.replay(RegistryTarget(state="success"), central, NOW) == []
        assert central.dispatched == []
    finally:
        replay_module.ROOT = original_root

# The controller's recovery is a separate runner job; the validation job's
# installed Python packages are not present in that job. A green test job does
# not prove recovery can import dispatch_manual (and hence ruamel.yaml).
from sync_repository_catalog import load_yaml

controller = load_yaml(
    (Path(__file__).resolve().parents[1] / ".github/workflows/validate-controller.yml")
    .read_text(encoding="utf-8")
)
recovery_steps = controller["jobs"]["replay-failed-play"]["steps"]
install_idx, install_step = next(
    (i, step) for i, step in enumerate(recovery_steps)
    if step.get("name") == "Install Play recovery Python dependencies"
)
python_idx = next(
    i for i, step in enumerate(recovery_steps)
    if str(step.get("uses") or "").startswith("actions/setup-python@")
)
run_idx = next(
    i for i, step in enumerate(recovery_steps)
    if step.get("name") == "Replay verified prior Play checkout failures"
)
assert python_idx < install_idx < run_idx
assert "ruamel.yaml==0.18.15" in install_step["run"]
assert install_step["if"] == recovery_steps[run_idx]["if"]

# A repair to the recovery job itself must trigger recovery on the next merge.
# Previously only edits to the publisher/script were checked; the dependency
# installation fix changed validate-controller.yml and silently skipped replay.
detect_step = next(step for step in recovery_steps if step.get("name") == "Detect publisher or recovery runner changes")
assert ".github/workflows/validate-controller.yml" in detect_step["run"]
assert "scripts/replay_failed_play.py" in detect_step["run"]
assert ".github/workflows/android-play-release.yml" in detect_step["run"]

print("Play checkout replay regression test passed")

# Transient GitHub GET failures must not abort the checkout recovery job; a
# retry is safe only for reads. A POST may have succeeded even if it returned
# HTTP 500 and must never be silently issued a second time.
import io
import urllib.error
from unittest.mock import MagicMock, patch
from sync_repository_catalog import GitHub, ApiError

def http_failure(code):
    return urllib.error.HTTPError(
        "https://api.github.com/repos/HereLiesAz/illumera/commits",
        code, "GitHub failure", {}, io.BytesIO(b'{"message":"Server Error"}'),
    )

success = MagicMock()
success.__enter__.return_value.status = 200
success.__enter__.return_value.headers = {}
success.__enter__.return_value.read.return_value = b'{"commits":2}'
with patch("urllib.request.urlopen", side_effect=[http_failure(500), success]) as opened, patch("time.sleep"):
    assert GitHub("fake-token").json("GET", "/repos/HereLiesAz/illumera/commits") == {"commits": 2}
    assert opened.call_count == 2

for method, code in (("GET", 404), ("POST", 500)):
    with patch("urllib.request.urlopen", side_effect=http_failure(code)) as opened, patch("time.sleep"):
        try:
            GitHub("fake-token").json(method, "/repos/HereLiesAz/illumera/commits")
            raise AssertionError("Expected GitHub API failure")
        except ApiError as exc:
            assert f"-> {code}:" in str(exc)
        assert opened.call_count == 1, (method, code, opened.call_count)

print("GitHub transient GET recovery regression passed")
