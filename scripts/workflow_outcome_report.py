#!/usr/bin/env python3
"""Record verified Actions outcomes without invoking a coding agent.

GitHub supplies the conclusion and logs. The controller publishes deterministic
metadata, not analysis, and never sends repository content to a model provider.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from sync_repository_catalog import ApiError, CENTRAL_REPOSITORY, GitHub, OWNER_ID
from workflow_outcomes import (
    CONCLUSIONS, binding_path, latest_path, ledger_read, ledger_update,
    positive_id, receipt_path, workflow_path,
)

ROOT = Path(__file__).resolve().parents[1]
TRACKER = "# central-run-tracker: HereLiesAz/workflows"


def validate_context(central, *, repository, repository_id, execution, run_id, attempt,
                     root=ROOT):
    """Resolve the original repository from trusted registry and dispatch records."""
    repository_id = positive_id(repository_id)
    run_id = positive_id(run_id)
    attempt = positive_id(attempt)
    manifest = json.loads((root / "registry" / repository_id / "manifest.json").read_text())
    registered = manifest["repository"]
    canonical = registered["full_name"]
    if (not re.fullmatch(r"HereLiesAz/[A-Za-z0-9_.-]+", canonical, re.I)
            or canonical.casefold() == CENTRAL_REPOSITORY.casefold()
            or canonical.casefold() != repository.casefold()
            or str(registered["id"]) != repository_id
            or int(registered["owner_id"]) != OWNER_ID):
        raise ValueError("target does not match the registered original repository")
    binding = None
    if execution.casefold() == CENTRAL_REPOSITORY.casefold():
        execution = CENTRAL_REPOSITORY
        binding, _ = ledger_read(central, binding_path(run_id))
        if (not binding or binding["repository"].casefold() != canonical.casefold()
                or str(binding["repository_id"]) != repository_id
                or str(binding["central_run_id"]) != run_id):
            raise ValueError("central execution has no matching original repository binding")
        workflow_path(binding["central_workflow"])
        workflow_path(binding["workflow_path"])
    elif execution.casefold() == canonical.casefold():
        execution = canonical
    else:
        raise ValueError("execution repository is neither the origin nor its central executor")
    return {
        "repository": canonical, "repository_id": repository_id, "execution": execution,
        "run_id": run_id, "attempt": attempt, "binding": binding, "manifest": manifest,
    }


def verify_target_token(target, context):
    """Verify that the reporter's installation token covers exactly the original repository."""
    installations = target.json("GET", "/installation/repositories?per_page=100")
    repos = installations.get("repositories") or []
    if (installations.get("total_count") != 1 or len(repos) != 1
            or str(repos[0].get("id")) != context["repository_id"]):
        raise RuntimeError("repository read token is not restricted to exactly the original repository")
    repo = target.repo(context["repository"])
    if (str(repo["id"]) != context["repository_id"] or repo.get("private") is not False
            or int(repo["owner"]["id"]) != OWNER_ID
            or repo["full_name"].casefold() != context["repository"].casefold()):
        raise RuntimeError("original repository is no longer eligible for public outcome reporting")
    return repo


def resolve_outcome(context, target, central):
    """Read the exact run attempt, excluding generated central hand-off trackers."""
    execution = context["execution"]
    run_id, attempt = context["run_id"], context["attempt"]
    central_run = execution == CENTRAL_REPOSITORY
    gh = central if central_run else target
    run = gh.json("GET", f"/repos/{execution}/actions/runs/{run_id}/attempts/{attempt}")
    expected_id = os.environ.get("GITHUB_REPOSITORY_ID") if central_run else context["repository_id"]
    if (str(run.get("id")) != run_id or str(run.get("run_attempt")) != attempt
            or run.get("status") != "completed"
            or str((run.get("repository") or {}).get("id")) != expected_id):
        raise RuntimeError("GitHub run attempt is not the requested completed execution")
    path = workflow_path(run["path"])
    if central_run:
        binding = context["binding"]
        if path != binding["central_workflow"]:
            raise ValueError("central run workflow does not match its immutable binding")
        path = binding["workflow_path"]
        sha = binding["target_sha"]
        ref = binding["target_ref"]
    else:
        same_head = str((run.get("head_repository") or {}).get("id")) == context["repository_id"]
        sha = str(run.get("head_sha") or "") if same_head else ""
        ref = str(run.get("head_branch") or "")
        entry = (context["manifest"].get("workflows") or {}).get(path) or {}
        source = None
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            try:
                source, _ = target.get_file(context["repository"], path, ref=sha)
            except ApiError as exc:
                if "-> 404:" not in str(exc):
                    raise
        if source is not None and TRACKER in source.splitlines()[:16]:
            return None
        if source is None and entry.get("status") == "active":
            # Can't establish that this was a real pre-migration run, rather than a
            # generated hand-off. Do not let an ambiguous success mask central failure.
            return None
    conclusion = run.get("conclusion")
    if conclusion not in CONCLUSIONS:
        raise RuntimeError("completed run has no recognized GitHub conclusion")
    created = str(run.get("created_at") or "")
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", created):
        raise ValueError("invalid GitHub run creation time")
    return {
        "repository": context["repository"], "repository_id": context["repository_id"],
        "workflow_path": path, "execution_repository": execution,
        "run_id": run_id, "attempt": attempt, "created_at": created,
        "conclusion": conclusion, "target_sha": sha, "target_ref": ref,
        "event": str(run.get("event") or ""),
    }


def publish_terminal_check(target, outcome):
    """Mirror a central terminal outcome onto the original repository's commit.

    Native local Actions already publish their own checks. Use a distinct check
    name to avoid replacing the existing status/check contexts or their log tails.
    """
    if outcome["execution_repository"] != CENTRAL_REPOSITORY:
        return
    sha = outcome["target_sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("central execution has no original commit SHA")
    run_id, attempt = positive_id(outcome["run_id"]), positive_id(outcome["attempt"])
    endpoint = f"/repos/{outcome['repository']}/check-runs"
    run_url = f"https://github.com/{CENTRAL_REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}"
    logs_url = f"https://api.github.com/repos/{CENTRAL_REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}/logs"
    external_id = f"workflow-outcome:{run_id}:{attempt}"
    name = "Workflow outcome / " + outcome["workflow_path"].rsplit("/", 1)[-1]
    # A retry after the check was created must not ordinarily create another one.
    import urllib.parse
    query = urllib.parse.urlencode({"check_name": name, "filter": "all", "per_page": 100})
    checks = target.json("GET", f"/repos/{outcome['repository']}/commits/{sha}/check-runs?{query}")
    if any(check.get("external_id") == external_id and check.get("details_url") == run_url
           and check.get("status") == "completed" for check in checks.get("check_runs", [])):
        return
    conclusion = outcome["conclusion"]
    target.json("POST", endpoint, {
        "name": name, "head_sha": sha, "status": "completed",
        "conclusion": "failure" if conclusion == "startup_failure" else conclusion,
        "external_id": external_id, "details_url": run_url,
        "output": {
            "title": "Workflow completed: " + conclusion,
            "summary": f"GitHub conclusion: {conclusion}\n\n"
                       f"[Run attempt {attempt}]({run_url}) · [Full log archive]({logs_url})\n\n"
                       "The archive remains in the execution repository and is subject to GitHub access and retention.",
        },
    })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args()
    central = GitHub(os.environ["CENTRAL_GITHUB_TOKEN"])
    context = validate_context(central, repository=os.environ["TARGET_REPOSITORY"],
        repository_id=os.environ["TARGET_REPOSITORY_ID"], execution=os.environ["EXECUTION_REPOSITORY"],
        run_id=os.environ["OBSERVED_RUN_ID"], attempt=os.environ["OBSERVED_RUN_ATTEMPT"])
    if args.validate:
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write("repository_name=" + context["repository"].split("/", 1)[1] + "\n")
        return
    target = GitHub(os.environ["TARGET_REPORT_TOKEN"])
    verify_target_token(target, context)
    outcome = resolve_outcome(context, target, central)
    if outcome is None:
        print("Generated hand-off or ambiguous tracker; no execution outcome to report.")
        return
    execution_id = os.environ["GITHUB_REPOSITORY_ID"] if context["binding"] else context["repository_id"]
    receipt = receipt_path(execution_id, context["run_id"], context["attempt"])
    seen, _ = ledger_read(central, receipt)
    if seen is not None:
        print("This exact run attempt has already been reported.")
        return
    ledger_update(central, latest_path(context["repository_id"], outcome["workflow_path"]), outcome,
                  latest=True)
    publish_terminal_check(target, outcome)
    ledger_update(central, receipt, {
        "repository_id": context["repository_id"], "execution_id": execution_id,
        "run_id": context["run_id"], "attempt": context["attempt"],
    })
    print("Recorded authoritative workflow outcome.")


if __name__ == "__main__":
    main()
