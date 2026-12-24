# Widen secondary executor to all target workflows

Decision (Az): fork `Azcamehere/workflows-overflow` already holds repo-level secrets; segregation is not a trust boundary. Route every target workflow, releases included. Keep pinned-SHA and binding checks (routing correctness, not security).

## Design

Eligible = any action with a binding whose `central_workflow` is a `.github/workflows/*.yml` path and whose `guard[central_workflow]` is a 40-hex blob SHA. Replace every use of the constant `OVERFLOW_PATH` with `binding.central_workflow`.

Out of scope, always primary (they authenticate to the Worker via primary-only OIDC or are the controller itself):
gateway, sync-*, validate-controller, ci-validation (OIDC check at index.js:864), remote-run-result, cancel-runs, ci-status-dashboard, clear-cache, workflow-hygiene-audit, cloudflare-worker-deploy, version-contract-sync, kaggle-session-diagnostics.

## Steps

- [x] 1. execution-pools.js: add `CONTROLLER_ONLY` set; `secondaryEligible`, `bindingMatchesRun`, `verifyExecutor`, `chooseExecutor` use `binding.central_workflow`. Fork precondition becomes "workflow at that path is active and blob == guard", not "only codeql active".
- [x] 2. index.js `receiveExecutorToken` (~1266): derive path from `claims.workflow_ref`, require it equals `binding.central_workflow`; `run.path` check likewise.
- [x] 3. index.js ~558 (duplicate cancel `extra`): match any eligible central path, not `OVERFLOW_PATH`.
- [x] 4. Review outcome-events.js:340-446, workflow-progress.js:70, smart-cancel.js:86 for hardcoded codeql assumptions.
- [x] 5. Tests: execution-pools, workflow-progress, smart-cancel, outcome-events. Regression: controller-only paths stay primary; ambiguous POST never retried on other account.
- [x] 6. Docs: SECONDARY_EXECUTOR.md, README.md:37, drop "no secrets / only codeql" language.
- [x] 7. Audit and align the fork. All 14 files in `.github/disabled-workflows/` are controller-only and stay disabled; restoring them would violate the routing contract. The five active target workflows and reusable `version-contract.yml` now match primary byte-for-byte. Android Play had drifted and was synced by [fork PR #11](https://github.com/Azcamehere/workflows-overflow/pull/11), merged at `4840d4f4298f4497bb9c158573d7f0619e854bc4`. Historical fork runs exist for all five active workflows; the first post-sync Android Play run remains pending.

## Risks to verify before step 7

- Central workflows call `github.repository`-dependent steps and `central_check_*` jobs that report to the Worker; each must be run once on the fork to confirm.
- Release workflows on the fork: ambiguous dispatch POST is not retried on the other account (existing rule), so a lost POST stalls a release until manual rerun.


## Controller validation and webhook follow-ups

- [x] Audit duplicate `validate-controller` runs. PR #396's timeline shows four close/reopen cycles; each `reopened` event triggered validation alongside `synchronize` events for branch commits. `concurrency.cancel-in-progress: true` cancelled the redundant run before any steps (run 51571465014 had no steps). No workflow code change is required.
- [x] Verify repository-sync batching and no-op behavior. `IdempotentGitHub.flush_central_batch` publishes central registry changes in one atomic commit; `sync-all-repositories.yml` folds shard branches into one commit and skips an empty tree; `scripts/test_repository_sync_batch.py` covers both. No additional batching change is required.
- [x] Distinguish target CI events from controller validation. A target workflow that subscribes to both `push` and `pull_request` may receive both for one SHA; the PR event can cancel the push run through target-workflow concurrency. Do not globally deduplicate without workflow-specific trigger semantics.
- [ ] Operational rule: batch PR edits into one tree/commit and never close/reopen a PR to force validation. Use `rerun_failed_jobs` for failed checks.
- [x] Audit target-repository webhook registrations and subscribed event types: the scheduled sync run `51599525352` configured 15/16 manifests. Stencil Artist is registered with hook `715483504` for `push`, `workflow_job`, and `workflow_run`. The remaining `HereLiesAz/onwordly` repository is archived and intentionally skipped. Audit the separate overflow executor route and verify its next Android Play dispatch.

# Automatic upstream synchronization

- [x] Inspect synchronization implementation, Lunch Heir registration, workflow trigger and prior branch divergence.
- [x] Replace blanket conflict aborts with tested path-aware downstream/upstream/append-only policy; reject unclassified semantic conflicts.
- [x] Preserve Lunch Heir automation, four-part version state, branding, backup, Folder/Group and smart-folder feature files.
- [x] Verify merge parents, owned paths, stale-event handling, idempotency and non-force push ordering in integration tests.
- [x] Document the operational contract in `docs/UPSTREAM_SYNC.md`.
- [x] Run the full controller validation suite and merge the feature PR: PR #400 merged at `fbe78b674d8dec3de58162a5dfaf8d2c34349ad1`; `Validate controller` passed on run `51599073537`. The separate Cloudflare Workers Builds check reported failure on the PR, but no Worker source changed.
- [ ] Trigger Lunch Heir synchronization; verify build/CI outcome and exact upstream/downstream ancestry. The target tracker supports `workflow_dispatch`, but no workflow-dispatch action is exposed by the connected GitHub tools; do not claim a dispatch. The daily tracker schedule remains the next automatic attempt.
- [x] Re-audit webhook registration state after scheduled retry: 15/16 target manifests now have `worker_url_configured=true`; Stencil Artist is configured and has no longer been blocked by the earlier registration failure. The only false manifest belongs to archived `onwordly`.
- [x] Reassess proposed Worker `/register` diagnostics: no production Worker change was deployed or needed after scheduled retry `51599525352` registered all 15 active targets. Keep diagnostics out of scope unless a future active repository reproduces the registration failure.
- [x] Diagnose the 2026-12-24 folder conflicts: upstream moved common gesture sources into `gestures/folder`; Git's directory-rename detection tried to relocate fork-added Kotlin files into that path. Add a Lunch Heir-only profile switch that keeps those downstream additions at their existing package path, with a local-Git regression test. Preserve the Lunch Heir README explicitly.
- [ ] Manually integrate the remaining shared `LawnchairBackup.kt` conflict. Upstream's staged, rollback-safe restore pipeline supersedes the fork's in-process preference reload; retain the independent Lunch Heir backup creation improvements only where compatible. Do not blanket-preserve this file.
