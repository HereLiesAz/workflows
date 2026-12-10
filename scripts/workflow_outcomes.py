"""Repository-scoped workflow outcomes. Only GitHub outcome metadata belongs in the public ledger."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request

try:
    from .sync_repository_catalog import ApiError, CENTRAL_REPOSITORY
except ImportError:
    from sync_repository_catalog import ApiError, CENTRAL_REPOSITORY

LEDGER_BRANCH = "ci-status"
README_PATH = ".github/README.md"
BEGIN = "<!-- central-workflow-outcomes:begin -->"
END = "<!-- central-workflow-outcomes:end -->"
WORKER_URL = "https://workflows.hereliesaz.workers.dev"
CONCLUSIONS = frozenset({
    "success", "failure", "cancelled", "skipped", "neutral", "timed_out",
    "action_required", "stale", "startup_failure",
})


def positive_id(value) -> str:
    """Reject untrusted identifiers before constructing API or ledger paths."""
    result = str(value)
    if not re.fullmatch(r"[1-9][0-9]{0,19}", result):
        raise ValueError("invalid numeric identifier")
    return result


def workflow_path(value) -> str:
    """Normalize GitHub's run path, which can carry an @ref suffix."""
    result = str(value).split("@", 1)[0]
    if not re.fullmatch(r"\.github/workflows/[^/\\\x00-\x1f]+\.ya?ml", result):
        raise ValueError("invalid workflow path")
    return result


def binding_path(run_id) -> str:
    return f"outcomes/bindings/{positive_id(run_id)}.json"


def latest_path(repository_id, path) -> str:
    digest = hashlib.sha256(workflow_path(path).encode()).hexdigest()
    return f"outcomes/latest/{positive_id(repository_id)}/{digest}.json"


def receipt_path(execution_id, run_id, attempt) -> str:
    return f"outcomes/receipts/{positive_id(execution_id)}/{positive_id(run_id)}/{positive_id(attempt)}.json"


def ledger_read(gh, path: str):
    """Return the record and its optimistic-write SHA, or (None, None) for a missing file."""
    try:
        data, sha = gh.get_file(CENTRAL_REPOSITORY, path, ref=LEDGER_BRANCH)
    except ApiError as exc:
        if "-> 404:" not in str(exc):
            raise
        return None, None
    return json.loads(data), sha


def ledger_update(gh, path: str, record: dict, *, latest=False) -> bool:
    """CAS write. Immutable bindings/receipts never change; older runs cannot replace latest."""
    for retry in range(6):
        current, sha = ledger_read(gh, path)
        if current is not None:
            if current == record:
                return False
            if not latest:
                raise RuntimeError("conflicting immutable workflow outcome record")
            def order(item):
                return (str(item["created_at"]), int(item["run_id"]), int(item["attempt"]))
            if order(current) >= order(record):
                return False
        payload = {
            "message": "Record workflow outcome",
            "branch": LEDGER_BRANCH,
            "content": base64.b64encode((json.dumps(record, sort_keys=True) + "\n").encode()).decode(),
        }
        if sha:
            payload["sha"] = sha
        try:
            gh.json("PUT", f"/repos/{CENTRAL_REPOSITORY}/contents/{path}", payload)
            return True
        except ApiError as exc:
            if not any(f"-> {status}:" in str(exc) for status in (409, 422)) or retry == 5:
                raise
            time.sleep(0.2 * (retry + 1))
    raise AssertionError("unreachable")


def notify_completed_attempt(run_id, attempt):
    """Repair a fast completion using the existing gateway's OIDC identity, not another run."""
    request_url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    separator = "&" if "?" in request_url else "?"
    oidc = urllib.request.Request(
        request_url + separator + urllib.parse.urlencode({"audience": "hereliesaz-workflows"}),
        headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]},
    )
    with urllib.request.urlopen(oidc, timeout=15) as response:
        token = json.load(response)["value"]
    request = urllib.request.Request(
        WORKER_URL + "/outcome/complete",
        data=json.dumps({"run_id": positive_id(run_id), "attempt": positive_id(attempt)}).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        if not json.load(response).get("recorded"):
            raise RuntimeError("Worker did not record completed central attempt")


def record_central_binding(gh, response, repository, repository_id, source_path, central_path, request,
                           notify=notify_completed_attempt):
    """Associate an API-returned central run ID with its actual origin, not its display name.

    The completion webhook can beat this write. Recheck the run after recording the binding;
    if it already finished, notify the same idempotent Worker from the existing gateway.
    """
    run_id = positive_id((response or {}).get("workflow_run_id"))
    record = {
        "central_run_id": run_id,
        "repository": repository,
        "repository_id": positive_id(repository_id),
        "workflow_path": workflow_path(source_path),
        "central_workflow": workflow_path(central_path),
        "target_sha": str(request.get("check_sha") or request.get("sha") or ""),
        "target_ref": str(request.get("ref_name") or request.get("ref") or ""),
    }
    ledger_update(gh, binding_path(run_id), record)
    run = gh.json("GET", f"/repos/{CENTRAL_REPOSITORY}/actions/runs/{run_id}")
    if run.get("status") == "completed":
        notify(run_id, run.get("run_attempt"))
    return run_id


def render_readme(current, manifest: dict, worker_url=WORKER_URL) -> str:
    """Replace only the controller-owned section of .github/README.md."""
    repo = manifest.get("repository") or {}
    repository_id = positive_id(repo["id"])
    rows = []
    for path, entry in sorted((manifest.get("workflows") or {}).items()):
        if not isinstance(entry, dict) or entry.get("status") not in {"active", "local", "blocked"}:
            continue
        path = workflow_path(path)
        label = str(entry.get("name") or path.rsplit("/", 1)[-1])
        label = re.sub(r"[\x00-\x1f]", " ", label)
        label = label.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        label = re.sub(r"([\\|`\[\]_*])", r"\\\1", label)
        mode = "Central" if entry.get("status") == "active" else "Local"
        query = urllib.parse.urlencode({"workflow": path})
        url = f"{worker_url.rstrip('/')}/outcome/{repository_id}?{query}"
        rows.append(f"| {label} | {mode} | [![Latest outcome]({url})]({url}&view=run) |")
    section = "\n".join([
        BEGIN, "## Workflow outcomes", "",
        "Latest completed execution across refs. Badges link to the exact run attempt.",
        "Central logs and outcome records are stored on this repository's `workflow-outcomes` branch.",
        "Central hand-off tracker runs do not count as execution. Reusable workflows are reported by their callers.",
        "A grey unknown badge means no recorded outcome. No logs are stored in this README.",
        "", "| Workflow | Execution | Outcome |", "| --- | --- | --- |", *rows, "", END,
    ])
    if current is None:
        return "# Repository automation\n\n" + section + "\n"
    if BEGIN not in current and END not in current:
        return current + ("" if current.endswith("\n\n") else "\n" if current.endswith("\n") else "\n\n") + section + "\n"
    if current.count(BEGIN) != 1 or current.count(END) != 1 or current.index(BEGIN) > current.index(END):
        raise ValueError("ambiguous managed workflow outcome README section")
    start = current.index(BEGIN)
    end = current.index(END) + len(END)
    return current[:start] + section + current[end:]


def stage_readme(gh, repository, branch, manifest, staged, worker_url=WORKER_URL):
    """Use the existing batched target sync rather than committing on every outcome."""
    try:
        current, _ = gh.get_file(repository, README_PATH, ref=branch)
    except ApiError as exc:
        if "-> 404:" not in str(exc):
            raise
        current = None
    staged[README_PATH] = (render_readme(current, manifest, worker_url or WORKER_URL),
                           "Refresh repository workflow outcome badges")
