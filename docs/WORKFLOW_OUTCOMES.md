# Workflow outcomes

Repository synchronization maintains an outcome section in each registered public repository's `.github/README.md`, preserving text outside the managed markers. GitHub may prioritize this README over the root README. Badges report the latest completed real execution across refs. Local CI runs and keeps its native Actions logs locally. Generated central hand-off trackers do not count as executions.

## No reporting Actions runs

The existing Worker receives signed `workflow_run.completed` events. It re-fetches the exact completed attempt, validates the immutable dispatch binding and current public repository identity, and records the conclusion. No extra Actions workflow, model, or model credential is used. The existing gateway's OIDC identity can repair a fast completion that preceded binding creation; this runs inside the existing gateway job. The Worker persists pending copies on the controller's data-only ci-status branch and its existing cron retries interrupted copies.

## Original repository logs

For central runs the Worker copies the exact GitHub attempt ZIP to the original repository's `workflow-outcomes` branch, at `runs/<run-id>/<attempt>/`. Each directory contains `outcome.json` and either `logs.zip` or numbered `logs.zip.part-*` files. Concatenate parts in filename order before unzipping. Each part's byte count and Git blob SHA are in the index. A reader needs only ordinary read access to the original repository; no controller token is shared. The branch is an orphan containing data only. Commits carry [skip ci], ref updates are non-force, and the Worker discards its push/create/delete events. Existing check contexts remain intact. A terminal Check Run links to the original-repository directory after the record is committed. A central badge links there too; local badges link to native Actions.

The Worker mints a single-repository contents/write and checks/write App token for storage and notifications. The central log request uses the existing trusted Worker credential; authorization is not forwarded to redirected storage. Only registered public repositories are eligible. GitHub's already-masked logs are copied unchanged, are untrusted data, and become persistent public Git history on the original repository's data branch. No LLM or arbitrary execution is involved.

## Limits

GitHub may have no logs for an attempt, or the archive may exceed the Worker implementation's 64 MiB compressed-size limit. In either case the original outcome records an explicit unavailable reason, never a truncated successful archive. Larger-than-4 MiB archives are split into bounded parts. GitHub rate limits, delivery failures and branch conflicts can delay delivery; pending central copies are retried by the existing Worker cron. The retry sweep rotates across pending files and attempts at most three per invocation. It is not a general-purpose delivery service. Existing central runs without a dispatch binding, direct executions bypassing the registered dispatcher, private and self-managed repositories remain excluded. No historical backfill is performed. A particular coding agent still needs a Check Run subscription to wake automatically; reading stored outcomes does not require one.

Rollout requires Worker deployment, webhook subscriptions, original-repository App contents/write and checks/write permissions, and repository synchronization. Verify local success/failure, central success/failure/cancellation, repeated delivery, exact attempt archives, original-repository-only access and absence of additional reporting Actions runs.
