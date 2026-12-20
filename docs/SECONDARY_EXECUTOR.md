# Secondary executor setup

The existing Cloudflare Worker is the sole dispatcher. The primary repository
`HereLiesAz/workflows` remains authoritative for the catalog, target ownership, ledger,
deployment and release operations. `Azcamehere/workflows` (a public fork owned by the
dedicated automation account) provides a second execution pool, not another controller.
No additional Actions jobs are needed to schedule or report work.

## Commissioned state

The dedicated fork was commissioned in [913b593](https://github.com/Azcamehere/workflows/commit/913b5939100615c39ff539e0b742692d6617773e): only `codeql-scan.yml` is active, and 51 other workflow files were moved unchanged to `.github/disabled-workflows/`. Git history is retained. The primary opt-in is enabled; [activation deployment](https://github.com/HereLiesAz/workflows/actions/runs/50673861583) succeeded, including secondary webhook registration. This confirms activation, not an actual cross-account execution; verify a subsequent eligible run's executor identity, Check Run and original-repository archive.

## Commission

1. Sign in as Azcamehere. Install [Geministrator](https://github.com/apps/geministrator)
   on the fork only, granting the controller App Actions write, contents read and
   repository webhooks write. Verify the fork is public and Actions is enabled.
2. Keep only the fork's approved CodeQL workflow synchronized to primary main. Never perform a wholesale fork sync or merge primary main into the fork: it would restore archived controller workflows. Update the reviewed CodeQL blob on the fork by a dedicated commit and confirm it is the only active workflow. Enable
   `codeql-scan.yml` only; disable every other Actions workflow in the fork,
   especially gateway, sync, deploy and scheduled/controller workflows. Do not
   enable the secondary's controller or give it Cloudflare deployment credentials.
   The Worker never writes fork source or automatically syncs it; if the approved CodeQL workflow
   blobs differ it routes to primary. Registry-only primary commits do not require a resync.
3. Do not copy any primary repository secrets. The secondary CodeQL workflow obtains
   one-repository, short-lived Geministrator installation tokens via GitHub OIDC;
   the controller retains the App private key. Geministrator must have contents read,
   statuses write and security-events write on each eligible original repository.
   Public target checkout uses the executor’s read-only job token. Build jobs cannot mint OIDC credentials; an isolated artifact-upload job and the status jobs request separately
   scoped tokens. The existing Worker outcome reporter publishes the terminal Check Run.
4. Set the Actions repository variable `SECONDARY_EXECUTOR_ENABLED=true` on
   **HereLiesAz/workflows**, not the fork, and run the existing Validate controller
   workflow manually on main. Its deploy step passes the opt-in as a Worker variable
   and registers a separately signed `/executor-webhook` on the secondary repository.
   The deployment fails visibly if registration cannot complete. The secondary is
   not selected until its active CodeQL workflow, matching workflow blob, verified identity, and
   active lifecycle webhook are visible through its scoped App installation.

## Routing

The initial allowlist covers registered `codeql-scan.yml` runs on source push and
trusted pull request events. Ordinary project CI remains target-local so fundamental
testing does not depend on the central controller. Release/deploy jobs, remote runs,
manual and scheduled jobs and stale-contract fallbacks remain primary. No executor may be selected by a webhook payload.

The Worker compares queued, in-progress, pending, waiting and requested **run counts**
in the two execution repositories at dispatch time. This is a bounded pressure estimate,
not an exact account-wide inventory of free runner slots. It chooses the secondary only
when its pressure is lower; unknown/stale information leaves the primary intent untouched.
The selected endpoint and immutable origin binding are persisted before a non-idempotent
POST. An ambiguous POST result is never retried on the other account.

Duplicate CodeQL runs are matched by original repository, exact source workflow, central
workflow path, event and ref rather than the executor's repository-scoped workflow ID.
Only provably older runs qualify; timestamps determine ordering across accounts. Running
work keeps the existing strict halfway/history rule. Signed secondary lifecycle events
are accepted only for their original, exact bindings; logs and Checks use the target repo.
See [workflow outcomes](WORKFLOW_OUTCOMES.md). Inspect the source repository badge with `&view=json` for the exact execution repository, run ID, attempt and links; do not infer offload from the source tracker.

## Disable or recover

Set the primary Actions repository variable to `false` and run Validate controller.
This stops new secondary assignments. The dedicated webhook remains installed so existing
secondary executions can complete and report. Leave its installation and credentials in
place until outstanding jobs drain. A missing or stale fork is never used for new work.
