# Secondary executor setup

The existing Cloudflare Worker is the sole dispatcher. The primary repository
`HereLiesAz/workflows` remains authoritative for the catalog, target ownership, ledger,
deployment and release operations. `Azcamehere/workflows-overflow` (a public fork owned by the
dedicated automation account) provides a second execution pool for target workflows, releases included, not another controller.
No additional Actions jobs are needed to schedule or report work.

## Commissioned state

The dedicated fork was commissioned in [913b593](https://github.com/Azcamehere/workflows-overflow/commit/913b5939100615c39ff539e0b742692d6617773e). The active target workflows are `codeql-scan.yml`, `azphalt-ci.yml`, `android-play-release.yml`, `github-pages-deploy.yml`, and `android-github-release.yml`; controller workflows remain disabled. The reusable `version-contract.yml` is also active as a dependency. [PR #9](https://github.com/Azcamehere/workflows-overflow/pull/9) initially synchronized the five active workflows and reusable version contract. Android Play later drifted; [PR #11](https://github.com/Azcamehere/workflows-overflow/pull/11) restored its exact primary blob. Fork `main` is now `4840d4f4298f4497bb9c158573d7f0619e854bc4`; all five active target workflow blobs and `version-contract.yml` were rechecked against primary `main` and match. All 14 files under `.github/disabled-workflows/` are in `CONTROLLER_ONLY` (including `version-contract-sync.yml` and `kaggle-session-diagnostics.yml`), so none should be restored. Historical fork runs exist for all five active workflows; the first post-sync Android Play run remains to be observed. The primary opt-in is enabled; [activation deployment](https://github.com/HereLiesAz/workflows/actions/runs/50673861583) completed including secondary webhook registration. Cross-account execution is verified end to end: [Aive Android Play Release run 51011144497](https://github.com/Azcamehere/workflows-overflow/actions/runs/51011144497) ran in the fork, posted a successful commit status and Check Run to the original Aive commit, and archived its outcome at `runs/1504479950/51011144497/1`.

## Commission

1. Sign in as Azcamehere. Install [Geministrator](https://github.com/apps/geministrator)
   on the fork only, granting the controller App Actions write, contents read and
   repository webhooks write. Verify the fork is public and Actions is enabled.
2. Keep each enabled target workflow on the fork byte-identical to primary main (same Git blob). Never merge primary main into the fork wholesale: it would restore controller workflows. Controller workflows (gateway, sync-*, validate-controller, ci-validation, remote-run-result, cancel-runs, ci-status-dashboard, clear-cache, workflow-hygiene-audit, cloudflare-worker-deploy, version-contract-sync, kaggle-session-diagnostics) must stay disabled on the fork; the Worker never routes them there.
   The Worker never writes fork source or automatically syncs it; if a workflow's blob differs
   it routes that run to primary. Registry-only primary commits do not require a resync.
3. The fork holds repository-level secrets (owner decision; not segregated by environment), so workflows there read them directly. `codeql-scan.yml` additionally obtains
   one-repository, short-lived Geministrator installation tokens via GitHub OIDC;
   the controller retains the App private key. Geministrator must have contents read,
   statuses write and security-events write on each eligible original repository.
   Public target checkout uses the executor’s read-only job token. Build jobs cannot mint OIDC credentials; an isolated artifact-upload job and the status jobs request separately
   scoped tokens. The existing Worker outcome reporter publishes the terminal Check Run.
4. The opt-in is the `SECONDARY_EXECUTOR_ENABLED` var in `wrangler.jsonc`, so every deploy
   (Workers Builds on push to main, and the Validate controller deploy) carries it; a flag passed
   to only one of them is reset by the other. The Validate controller deploy registers a separately
   signed `/executor-webhook` on the secondary repository when the var is `"true"`.
   The deployment fails visibly if registration cannot complete. The secondary is
   not selected for a workflow until that workflow is active there, matching workflow blob, verified identity, and
   active lifecycle webhook are visible through its scoped App installation.

## Routing

Any registered central target workflow, releases and deploys included, is eligible for source push and
trusted pull request events, except the controller-only set. Ordinary project CI remains target-local so fundamental
testing does not depend on the central controller. Remote runs,
manual and scheduled jobs and stale-contract fallbacks remain primary. No executor may be selected by a webhook payload.

The Worker compares queued, in-progress, pending, waiting and requested **run counts**
in the two execution repositories at dispatch time. This is a bounded pressure estimate,
not an exact account-wide inventory of free runner slots. It chooses the secondary only
when its pressure is lower; unknown/stale information leaves the primary intent untouched.
The selected endpoint and immutable origin binding are persisted before a non-idempotent
POST. An ambiguous POST result is never retried on the other account.

Duplicate runs of one workflow are matched by original repository, exact source workflow, central
workflow path, event and ref rather than the executor's repository-scoped workflow ID.
Only provably older runs qualify; timestamps determine ordering across accounts. Running
work keeps the existing strict halfway/history rule. Signed secondary lifecycle events
are accepted only for their original, exact bindings; logs and Checks use the target repo.
See [workflow outcomes](WORKFLOW_OUTCOMES.md). Inspect the source repository badge with `&view=json` for the exact execution repository, run ID, attempt and links; do not infer offload from the source tracker.

## Capacity gate

With `CAPACITY_GATE_ENABLED` (`wrangler.jsonc`), a bound target dispatch is released to GitHub only when a pool
can start it: `running + pending < slots` (`EXECUTOR_SLOTS_PRIMARY` / `EXECUTOR_SLOTS_SECONDARY`, each account's
concurrent-job limit; the free tier gives 20 per account, shared by all its repos, so the primary is set to 10). Otherwise it stays in the repository's durable queue, which keeps the full dispatch
inputs that the Actions API never returns, so held work can still go to either pool.

- Nothing pending and a free slot: the run goes to the primary and the fork is not consulted.
- Pending runs ahead: it goes to the pool with the lighter load per slot, if that pool is verified (same checks as above).
- Both pools full: it is held. A finished run in either pool (`workflow_run` completed) wakes every held queue once
  (a registry kept in the `capacity-registry` queue instance); each re-checks and releases in FIFO order. A held dispatch is released anyway after 10 minutes.
- Controller dispatches, the gateway fallback and any lookup error are never held; they fail open to the old path.

Counts are read from the runs API at dispatch (cached 10 seconds), so the limit is soft under bursts. Waiting runs older than 24 hours are not counted, here or when choosing an executor: GitHub drops a job queued that long, but can list its run as queued indefinitely and refuse to cancel it. Runs already
queued at GitHub before the gate cannot be moved. Disable with `"CAPACITY_GATE_ENABLED": "false"` and merge.

## Disable or recover

Set `SECONDARY_EXECUTOR_ENABLED` to `"false"` in `wrangler.jsonc` and merge.
This stops new secondary assignments. The dedicated webhook remains installed so existing
secondary executions can complete and report. Leave its installation and credentials in
place until outstanding jobs drain. A missing or stale fork is never used for new work.
