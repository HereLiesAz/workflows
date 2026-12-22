# Threat model

This document records the trust boundaries for the central workflow controller. It is an
operational model, not a claim that GitHub repository settings enforce every control below.

## Assets

- Repository, package, signing, deployment, and provider credentials stored as repository
  or environment secrets.
- Target repository contents, releases, checks, statuses, issues, and deployment artifacts.
- The registry manifests, source snapshots, policy files, and compiled workflow catalog.
- Worker webhook secrets, signed event payloads, and dispatch authorization decisions.

## Trust boundaries

### Workflow dispatch inputs are untrusted

Every `workflow_dispatch` input is caller-controlled. Repository owner, repository name,
repository ID, branch, SHA, workflow name, and environment name must not be trusted merely
because they arrived together in one dispatch payload.

Before any target checkout, write operation, or environment-backed job:
1. Resolve the repository from GitHub's API using the supplied full name.
2. Compare the API's canonical `full_name` and numeric `id` with the supplied values.
3. When an environment is selected by repository name, compare the API's actual `name`
   with that environment name (case-insensitively).
4. For a workflow bound to one privileged repository, enforce its fixed full name and ID.
5. Do not run target code or post target statuses/checks when identity validation fails.

The generated workflow compiler implements the general name/ID gate. Fixed-identity
workflows such as Aive live verification and Azphalt signing add explicit immutable
repository-ID restrictions. Their finish/reporting jobs must not run after a failed
identity gate.

### Target code and secrets

- Never expose central credentials to code from an untrusted pull-request fork.
- Validate target identity before a job that loads a target-specific GitHub Environment.
- Do not execute target scripts in a job that holds broad central write credentials.
- Use per-job least-privilege permissions; use read-only defaults and elevate only the
  job that performs the required write.
- Checkouts of target repositories must use immutable commit SHAs and disable persisted
  checkout credentials unless later authenticated Git operations are explicitly needed.
- Environment names are selectors, not authorization. Authorization comes from the
  independently verified target repository identity and workflow policy.

### Third-party Actions and build supply chain

- Pin third-party Actions to full 40-character commit SHAs. A version comment may be
  added for readability but is not a pin.
- Pin downloaded executables and verify their published digest before execution.
- Review changes to pinned commits and update pins deliberately.
- Local composite actions referenced from this repository must also use full commit SHAs
  when consumed from another workflow or repository.

### Registry and source integrity

- A manifest entry is dispatchable only when its target workflow is live and its source
  snapshot is present and matches the recorded digest.
- Missing target workflow files must transition both `active` and `local` entries to
  `obsolete`; a deleted local workflow must not remain dispatchable.
- Centralized entries with a valid central binding are expected to have no target-side
  proxy and must not be marked obsolete for that reason.
- Registry mutations must remain batched, conflict-aware, and idempotent.
- Audit reports are generated artifacts. Regenerate them from the current tree rather than
  hand-editing counts or treating a stale committed report as current evidence.

### Worker event authentication

- Accept only signed events whose immutable repository ID and owner match the registry.
- Treat event payloads as data, never as instructions to select an executor, secret,
  workflow path, or arbitrary URL.
- Keep signature verification, timestamp/replay checks, destination allowlists, and
  payload-size limits in the authenticated ingress path.
- Do not forward secrets to secondary executors.

## Repository governance

The repository's GitHub ruleset must require pull requests, at least one independent
approval, and the relevant validation checks on `main`. Ruleset state is external to
this Git tree and must be verified in GitHub Settings/API after changes. As last inspected
on 2026-12-22, the active ruleset had no required approving reviews and no required status
checks. This is a residual governance risk until those settings are updated; a workflow
inside the repository cannot enforce its own branch protection against direct pushes.

## Incident response

If a workflow identity check fails, do not continue with status/check reporting or any
environment-backed job. Revoke or rotate any credential that may have been exposed,
inspect the affected Actions run and target repository audit log, and review all
environment secrets and deployment permissions before re-enabling the workflow.
