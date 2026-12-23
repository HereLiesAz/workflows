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
README_PATH = ".github/workflows/README.md"
AGENTS_PATH = "AGENTS.md"
# Existing files other agents read get the same block prepended, losslessly.
OTHER_AGENT_PATHS = (
    "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md", ".cursorrules",
)
CLAUDE_PATH = "CLAUDE.md"
CLAUDE_IMPORT = "@AGENTS.md\n"
AGENT_RULES_PATH = ".agent/rules/central-workflows.md"
AGENTS_GUIDANCE_V2 = """## Workflow outcomes and events

Before polling GitHub, read what the repo already records.

- **Where to look:** `.github/workflows/README.md` has a table with one outcome badge per workflow (Execution: Central or Local). Each badge URL on `workflows.hereliesaz.workers.dev` returns the latest outcome. Append `&view=run` for the run itself.
- **Logs:** per-run `outcome.json` and `logs.zip` live on the `workflow-outcomes` branch under `runs/<run-id>/<attempt>/` (primary) or `runs/1504479950/<run-id>/<attempt>/` (secondary). Use the badge JSON or terminal Check Run for the exact link. Fetch the branch and read them before guessing why a run failed. Central hand-off runs are trackers, not execution.
- **Hooking in:** do not poll or sleep. Subscribe to the PR (`subscribe_pr_activity`). CI results, reviews and comments arrive as events. When nothing is left to do, end your turn. An event wakes you.
- **Bots:** summaries and "review unavailable" notices are information, not tasks. Act only on a finding you have verified.
- **Honesty:** if you could not run a check, say so. A pending check is not a passing one."""
# Only exact historical controller-owned prefixes are eligible for replacement.
AGENTS_GUIDANCE_V1 = AGENTS_GUIDANCE_V2.replace(
    '- **Logs:** per-run `outcome.json` and `logs.zip` live on the `workflow-outcomes` branch under `runs/<run-id>/<attempt>/` (primary) or `runs/1504479950/<run-id>/<attempt>/` (secondary). Use the badge JSON or terminal Check Run for the exact link. Fetch the branch and read them before guessing why a run failed. Central hand-off runs are trackers, not execution.',
    '- **Logs:** per-run `outcome.json` and `logs.zip` live on the `workflow-outcomes` branch under `runs/<run-id>/<attempt>/`. Fetch the branch and read them before guessing why a run failed. Central hand-off runs are trackers, not execution.',
)
AGENTS_GUIDANCE_V3 = """## Workflow outcomes and events

Before polling GitHub, read what the repo already records.

- **Where to look:** `.github/workflows/README.md` lists outcomes by original workflow (Execution: Central or Local). Append `&view=json` to a badge URL for the exact `execution_repository`, `run_id`, `attempt`, `run_url` and, when available, `logs_url`. Append `&view=run` for the stored outcome/log directory or native execution. After cloning a template, verify the badge URL uses the new repository ID and confirm it in JSON when an outcome exists.
- **Logs:** central outcomes and logs live on the original repository's `workflow-outcomes` branch under `runs/<run-id>/<attempt>/` (primary) or `runs/1504479950/<run-id>/<attempt>/` (secondary). Use the JSON or terminal Check Run rather than guessing the path. Concatenate numbered ZIP parts if needed. Local CI logs remain in native Actions. A green hand-off tracker is not a green execution; a pending archive is not missing or failed.
- **Live reporting:** subscribe to the PR (`subscribe_pr_activity`) where available and use [the Worker progress stream](https://github.com/HereLiesAz/workflows/blob/main/docs/WORKFLOW_OUTCOMES.md#live-progress-subscriptions) for run/job lifecycle and archive updates. Reconnect with the last sequence; identify runs by execution repository, run ID and attempt. Never put bearer credentials in URLs. Do not poll, sleep, add a reporting workflow, or dispatch a duplicate run just to get results.
- **Execution:** ordinary CI stays in the target repository; the Worker directly dispatches eligible registered central workflows without a runner-bound gateway. The secondary account is CodeQL-only overflow, not another controller; do not copy central secrets or choose an executor in target workflow requests.
- **Bots:** summaries and "review unavailable" notices are information, not tasks. Act only on a finding you have verified.
- **Honesty:** if you could not run a check, say so. A pending check is not a passing one."""
CENTRAL_WORKFLOWS_GUIDANCE = """- **How automation works here:** workflows are centralized in `HereLiesAz/workflows` (public; you need no access to it and should not ask for it, everything you need is in this section). The files in `.github/workflows/` are trackers that only hand off. The real source lives in the controller's `registry/<repository-id>/`. A Worker (`workflows.hereliesaz.workers.dev`) receives this repo's webhooks, matches them to the registered triggers and dispatches the shared implementation. Results return as commit statuses and Check Runs on the commit. This repo's own CI (one workflow, the only one allowed to stay local; it reports with the `ci-report` action) runs in this repo, and its progress is on the controller's `ci-status` branch under `repositories/<repository-id>.json`.
- **Rules:** you MUST use the generalized workflows. Do not add a new workflow file here to get new automation: sync rejects an unregistered workflow file, and editing a tracker changes nothing that runs. Do not hard-code a repository name, copy a central secret, or choose an executor. At most one local CI per repository.
- **Setting up or changing a workflow:** submit the capability to `HereLiesAz/workflows` (use its "Generalized workflow submission" issue form, or a PR built from `templates/generalized-workflow.yml`). The workflow must declare `# workflow-policy: generalized-v1` and a generic `# workflow-purpose:`, take a required `target_repository` input, parameterize every repository-specific path, branch, package ID and artifact, declare each secret as `# required-secret: NAME | purpose` (reuse names from `policy/workflow-policy.json#secret_catalog`) and start with a `policy_secret_preflight` job. Scripts and composite actions that belong to this project stay here; the central run checks this repo out at the triggering SHA. After it merges, run "Sync repository workflows" (`sync-repository-manual.yml`) for this repo. Full rules: https://github.com/HereLiesAz/workflows/blob/main/docs/WORKFLOW_POLICY.md and https://github.com/HereLiesAz/workflows/blob/main/docs/REPOSITORY_ONBOARDING.md.
- **Where a failure is:** a central run executes in the controller's Actions (or the overflow `Azcamehere/workflows-overflow`), never here. Read its archived log on `workflow-outcomes` (above) before opening the controller. A failed sync is a `sync-repository` run in the controller."""
AGENTS_GUIDANCE = AGENTS_GUIDANCE_V3.replace("- **Bots:**", CENTRAL_WORKFLOWS_GUIDANCE + "\n- **Bots:**")
LEGACY_README_PATH = ".github/README.md"
GENERATED_HEADER = "# Repository automation\n\n"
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
        "target_event_name": str(request.get("event_name") or ""),
        "target_action": str((request.get("event") or {}).get("action") or ""),
        "target_base_ref": str(request.get("base_ref") or ""),
        "cancellation_ref": str(request.get("ref") or ""),
    }
    ledger_update(gh, binding_path(run_id), record)
    run = gh.json("GET", f"/repos/{CENTRAL_REPOSITORY}/actions/runs/{run_id}")
    if run.get("status") == "completed":
        notify(run_id, run.get("run_attempt"))
    return run_id


def render_readme(current, manifest: dict, worker_url=WORKER_URL) -> str:
    """Replace only the controller-owned section of the workflows-directory README."""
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
        "Latest completed execution across refs. Append `&view=json` to a badge URL for the exact executor, run/attempt and links; `&view=run` opens the archive when available, otherwise native Actions.",
        "Central outcomes and logs live on this repository's `workflow-outcomes` branch: `runs/<run-id>/<attempt>/` (primary) or `runs/1504479950/<run-id>/<attempt>/` (secondary). Local CI logs stay in native Actions.",
        "After cloning a starter, verify the badge URL uses the new repository ID and confirm it in JSON when an outcome exists; sync refreshes inherited badge IDs. [Live progress and log delivery](https://github.com/HereLiesAz/workflows/blob/main/docs/WORKFLOW_OUTCOMES.md#live-progress-subscriptions) are relayed by the Worker without a reporting Actions run.",
        "Central hand-off tracker runs do not count as execution. Reusable workflows are reported by their callers.",
        "A grey unknown badge means no recorded outcome. No logs are stored in this README.",
        "", "| Workflow | Execution | Outcome |", "| --- | --- | --- |", *rows, "", END,
    ])
    if current is None:
        return GENERATED_HEADER + section + "\n"
    if BEGIN not in current and END not in current:
        return current + ("" if current.endswith("\n\n") else "\n" if current.endswith("\n") else "\n\n") + section + "\n"
    if current.count(BEGIN) != 1 or current.count(END) != 1 or current.index(BEGIN) > current.index(END):
        raise ValueError("ambiguous managed workflow outcome README section")
    start = current.index(BEGIN)
    end = current.index(END) + len(END)
    return current[:start] + section + current[end:]


def optional_readme(gh, repository, path, ref):
    """Read only the requested file; absence is different from an empty document."""
    try:
        return gh.get_file(repository, path, ref=ref)
    except ApiError as exc:
        if "-> 404:" not in str(exc):
            raise
        return None, None


def controller_readme_commits(gh, repository, ref):
    """Find the known rollout writes in the legacy file's history, newest first.

    Match the exact controller commit messages, not dates, authors or user edits.
    """
    query = urllib.parse.urlencode({"sha": ref, "path": LEGACY_README_PATH, "per_page": 100})
    page = 1
    while True:
        commits = gh.json("GET", f"/repos/{repository}/commits?{query}&page={page}")
        if not isinstance(commits, list):
            raise RuntimeError("Invalid README commit history")
        for commit in commits:
            if commit.get("commit", {}).get("message", "").split("\n", 1)[0] in {
                "Centralize workflow bindings and version state [skip ci]",
                "Refresh workflow outcome badges [skip ci]",
                "Refresh registered workflow outcome badges [skip ci]",
            }:
                yield commit
        if len(commits) < 100:
            return
        page += 1


def legacy_readme_cleanup(current, original, introduced):
    """Remove only the owned block, restoring exact prior bytes when possible.

    A generated-only file is deleted only if history proves the file did not
    exist before the controller introduced the block.
    """
    if BEGIN not in current and END not in current:
        return current
    if current.count(BEGIN) != 1 or current.count(END) != 1 or current.index(BEGIN) > current.index(END):
        raise ValueError("ambiguous legacy workflow outcome README section")
    prefix = current[:current.index(BEGIN)]
    suffix = current[current.index(END) + len(END):]
    if introduced:
        if original is None and prefix == GENERATED_HEADER and suffix == "\n":
            return None
        if original is not None:
            separator = "" if original.endswith("\n\n") else "\n" if original.endswith("\n") else "\n\n"
            if prefix == original + separator and suffix == "\n":
                return original
    # Keep all user-authored text outside the managed markers. Do not infer ownership
    # from the header alone if historical evidence is missing.
    if introduced and original is None and prefix == GENERATED_HEADER:
        prefix = ""
    return prefix + suffix


def prepend_agents_guidance(current: str | None) -> str:
    """Refresh exact generated prefixes; preserve all repository-authored text.

    Historical copies may be stacked by earlier prefix-only synchronization.
    Recognize only complete known controller-owned blocks at the beginning;
    do not remove partial, edited, or later sections.
    """
    if not current:
        return AGENTS_GUIDANCE + "\n"
    remainder = current
    versions = (AGENTS_GUIDANCE, AGENTS_GUIDANCE_V3, AGENTS_GUIDANCE_V2, AGENTS_GUIDANCE_V1)
    matched = []
    first_eol = "\n"
    while True:
        for version in versions:
            for eol in ("\n", "\r\n"):
                prefix = version.replace("\n", eol)
                if remainder == prefix or remainder.startswith(prefix + eol):
                    if not matched:
                        first_eol = eol
                    matched.append(version)
                    remainder = remainder[len(prefix):]
                    # A generated prepend used two line breaks; a standalone block one.
                    if remainder.startswith(eol * 2):
                        remainder = remainder[len(eol) * 2:]
                    elif remainder.startswith(eol):
                        remainder = remainder[len(eol):]
                    break
            else:
                continue
            break
        else:
            break
    if matched == [AGENTS_GUIDANCE]:
        return current
    if not matched:
        return AGENTS_GUIDANCE + "\n\n" + current
    prefix = AGENTS_GUIDANCE.replace("\n", first_eol)
    return prefix + (first_eol * 2 + remainder if remainder else first_eol)


def agent_guidance_paths() -> tuple:
    return (*OTHER_AGENT_PATHS, AGENT_RULES_PATH)


def stage_other_agent_files(gh, repository, branch, staged):
    """Carry the guidance into every other file an agent reads, never overwriting authored text.

    Existing files get the block prepended. CLAUDE.md is created as an import of AGENTS.md when
    neither it nor .claude/CLAUDE.md exists (Claude Code does not read AGENTS.md). An existing
    .agent directory gets one rules file; the directory is never created.
    """
    present = {}
    for path in OTHER_AGENT_PATHS:
        text, _ = optional_readme(gh, repository, path, branch)
        if text is not None:
            present[path] = text
            if path in (CLAUDE_PATH, ".claude/CLAUDE.md") and "@AGENTS.md" in text:
                continue  # already imports the guidance
            refreshed = prepend_agents_guidance(text)
            if refreshed != text:
                staged[path] = (refreshed, "Prepend workflow outcomes and events guidance")
    if CLAUDE_PATH not in present and ".claude/CLAUDE.md" not in present:
        staged[CLAUDE_PATH] = (CLAUDE_IMPORT, "Point Claude Code at AGENTS.md")
    rules, _ = optional_readme(gh, repository, AGENT_RULES_PATH, branch)
    if rules is not None or agent_directory_exists(gh, repository, branch):
        refreshed = prepend_agents_guidance(rules)
        if refreshed != rules:
            staged[AGENT_RULES_PATH] = (refreshed, "Prepend workflow outcomes and events guidance")


def agent_directory_exists(gh, repository, branch) -> bool:
    try:
        gh.json("GET", f"/repos/{repository}/contents/.agent?ref={branch}")
    except ApiError as exc:
        if "-> 404:" not in str(exc):
            raise
        return False
    return True


def stage_readme(gh, repository, branch, manifest, staged, worker_url=WORKER_URL):
    """Stage the nested report and root agent guidance together; migrate the legacy override."""
    current, _ = optional_readme(gh, repository, README_PATH, branch)
    legacy, _ = optional_readme(gh, repository, LEGACY_README_PATH, branch)
    staged[README_PATH] = (render_readme(current, manifest, worker_url or WORKER_URL),
                           "Refresh repository workflow outcome badges")
    agents, _ = optional_readme(gh, repository, AGENTS_PATH, branch)
    guidance = prepend_agents_guidance(agents)
    if guidance != agents:
        staged[AGENTS_PATH] = (guidance, "Prepend workflow outcomes and events guidance")
    stage_other_agent_files(gh, repository, branch, staged)
    if legacy is None or (BEGIN not in legacy and END not in legacy):
        return
    original = None
    introduced = False
    for commit in controller_readme_commits(gh, repository, branch):
        parents = commit.get("parents") or []
        if not parents:
            continue
        before, _ = optional_readme(gh, repository, LEGACY_README_PATH, parents[0]["sha"])
        if before is None or (BEGIN not in before and END not in before):
            after, _ = optional_readme(gh, repository, LEGACY_README_PATH, commit["sha"])
            if after is not None and BEGIN in after and END in after:
                original, introduced = before, True
                break
    restored = legacy_readme_cleanup(legacy, original, introduced)
    if restored != legacy:
        staged[LEGACY_README_PATH] = (restored, "Restore original GitHub landing-page README")
