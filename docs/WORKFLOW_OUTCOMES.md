# Workflow outcomes

Repository synchronization maintains an outcome section in each registered public repository's `.github/workflows/README.md`, preserving text outside the managed markers. The old `.github/README.md` path could hide the root README on GitHub; synchronization removes only its controller-owned block and deletes the generated-only file when its creation is proven by history. The README-only repair audits root README blobs in controller rollout commits, preserves later edits, skips archived repositories, and does not change workflow bindings or version files. Badges report the latest completed real execution across refs. Local CI runs and keeps its native Actions logs locally. Generated central hand-off trackers do not count as executions.

## Repository agent guidance

The same synchronization (including documentation-only repair) prepends the shared `Workflow outcomes and events` section to root `AGENTS.md`. It creates the file if absent, refreshes only complete known controller-generated prefixes, collapses repeated known prefixes, and preserves repository-authored text. An edited or partial block is not deleted. A default-branch push that touches either document requests the existing repository sync via the registered webhook and Worker; missing files or removed guidance are recreated on that sync. Incomplete merge path lists are recovered from the compare API, with uncertain default-branch deliveries requesting sync rather than silently missing repairs. Controller `[skip ci]` pushes are still ignored to prevent loops; documents removed in explicitly skipped pushes are repaired on the next sync. Documentation is rendered from an immutable target commit and the batched write rejects a concurrent branch change. No additional reporting workflow or scheduled job is introduced.

The block is self-contained, so an agent in a target repository needs no access to this one. Besides outcome and log locations it states how centralization works, the rules (use the generalized workflows, never add a workflow file for new automation, at most one local CI) and the steps to set up or change a workflow. The same synchronization prepends it to any existing `CLAUDE.md`, `.claude/CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md` and `.cursorrules`, writes `.agent/rules/central-workflows.md` when a `.agent` directory exists (never creating the directory), and creates `CLAUDE.md` containing `@AGENTS.md` when neither it nor `.claude/CLAUDE.md` exists, because Claude Code does not read `AGENTS.md`. Existing text is preserved. Edit the block in `scripts/workflow_outcomes.py` (`CENTRAL_WORKFLOWS_GUIDANCE`); keep the previous text as a historical version so existing copies migrate.

## No reporting Actions runs

The existing Worker receives signed `workflow_run.completed` events. It re-fetches the exact completed attempt, validates the immutable dispatch binding and current public repository identity, and records the conclusion. No extra Actions workflow, model, or model credential is used. The existing gateway's OIDC identity can repair a fast completion that preceded binding creation; this runs inside the existing gateway job. The Worker records the authoritative conclusion and durable pending copy before acknowledging the event. It performs the copy independently of the webhook response; its existing cron retries interrupted copies. Pending records retain the last failed stage and HTTP status, never exception bodies or signed URLs.

## Original repository logs

For central runs the Worker copies the exact GitHub attempt ZIP to the original repository's `workflow-outcomes` branch, at `runs/<run-id>/<attempt>/` for primary executions and `runs/1504479950/<run-id>/<attempt>/` for the verified secondary executor. Each directory contains `outcome.json` and either `logs.zip` or numbered `logs.zip.part-*` files. Concatenate parts in filename order before unzipping. Each part's byte count and Git blob SHA are in the index. A reader needs only ordinary read access to the original repository; no controller token is shared. The branch is an orphan containing data only. Commits carry [skip ci], ref updates are non-force, and the Worker discards its push/create/delete events. Existing check contexts remain intact. A terminal Check Run links to the original-repository directory after the record is committed. The badge reflects the actual conclusion even while copying; its JSON view explicitly says `logs_status: pending` until the archive is delivered. Append `&view=json` to a badge URL for the exact `execution_repository`, `run_id`, `attempt`, `run_url`, and available `logs_url`; `&view=run` opens the recorded archive when available, otherwise native Actions. Unknown outcomes link to the repository's Actions page. After cloning a template, verify the badge URL uses the new repository ID, not the template; confirm it in JSON when an outcome exists (unknown JSON has only the conclusion). Local CI badges link to native Actions; a CI the owner moved here (`central_ci`) is an ordinary central workflow, so its badge row reports the central run and its logs archive like any other.

The Worker mints a single-repository contents/write and checks/write App token for storage and notifications. The central log request uses the existing trusted Worker credential; authorization is not forwarded to redirected storage. Only registered public repositories are eligible. GitHub's already-masked logs are copied unchanged, are untrusted data, and become persistent public Git history on the original repository's data branch. No LLM or arbitrary execution is involved.

## Limits

GitHub may have no logs for an attempt, or the archive may exceed the Worker implementation's 64 MiB compressed-size limit. In either case the original outcome records an explicit unavailable reason, never a truncated successful archive. Larger-than-4 MiB archives are split into bounded parts. GitHub rate limits, delivery failures and branch conflicts can delay delivery; pending central copies are retried by the existing Worker cron. The retry sweep rotates across pending files and attempts at most three per invocation. It is not a general-purpose delivery service. Existing central runs without a dispatch binding, direct executions bypassing the registered dispatcher, private and self-managed repositories remain excluded. No historical backfill is performed. A particular coding agent still needs a Check Run subscription to wake automatically; reading stored outcomes does not require one.

Rollout requires Worker deployment, webhook subscriptions, original-repository App contents/write and checks/write permissions, and repository synchronization. Verify local success/failure, central success/failure/cancellation, repeated delivery, exact attempt archives, original-repository-only access and absence of additional reporting Actions runs.

Concurrent Contents API commits retain the original blob precondition during retries. If a registry write conflicts with a different blob, synchronization replans against the latest target and registry rather than overwriting a concurrent update. Dashboard rendering likewise starts from the latest ledger for each push attempt.

Repository registration isolates per-target lookup, OIDC, webhook and manifest-stamp failures. Each failed target remains a failed aggregate result; independent later targets still run. Dry-run does not acquire a registration OIDC token or call the registration endpoint.

Archived targets are read-only: registration and full or documentation-only synchronization skip them, retaining any existing manifest and publishing no target commits. A later unarchive makes the repository eligible for ordinary synchronization again.

An API failure during multi-workflow routing is recorded against the affected dispatch. Independent eligible workflows still dispatch. Direct routing quarantines failed or ambiguous intents durably and continues; the compatibility gateway reports a failed aggregate result. Ambiguous POST failures are not automatically replayed; inspect the original run before any manual retry. Registry and workflow-binding validation remain mandatory.

## Live progress subscriptions

**Currently off** (`PROGRESS_RELAY_ENABLED: "false"` in `wrangler.jsonc`). It writes several Durable
Object rows per run and job event, enough to exhaust the free daily limit of 100,000 and fail every
Durable Object in the account. While off, no events are recorded and streams only replay old ones.
Use the outcome records instead. Set it to `"true"` on a paid Workers plan.

The Worker also relays signed `workflow_run` and `workflow_job` lifecycle events independently of
Actions capacity. Each registered public repository has its own durable replay stream. Central runs
resolve through the immutable outcome binding to the original repository and source workflow;
the per-run inbox retains early job events until that binding appears. Local hand-off trackers are
excluded. Controller-only runs use the controller repository's own stream.

Read recent events or open a WebSocket on the same URL:

```text
GET https://workflows.hereliesaz.workers.dev/workflow-events/<repository-id>?after=<last-sequence>
wss://workflows.hereliesaz.workers.dev/workflow-events/<repository-id>?after=<last-sequence>
Authorization: Bearer <GitHub token with repository and Actions read access>
```

A replay returns `earliest`, `latest`, `gap`, and ordered `events`. WebSocket clients receive a
`hello` frame with cursor bounds and subscription expiry, then `event` frames containing a sequence
and the event. Save the last processed sequence and reconnect with `after`; if `gap` is true, older
frames have expired from the 256-event replay window (or the cursor is ahead of the stream).
Consult the existing CI ledger and outcome records for history. GitHub may deliver lifecycle events
out of order: use the execution repository, run ID, attempt and job ID and prefer terminal states over late nonterminal
updates. Connections expire after 15 minutes and must reauthenticate; at most 64 simultaneous
connections are accepted per repository. GitHub tokens are checked with GitHub, never placed in
URLs, replay records, or socket attachments.

Lifecycle frames include run/attempt, source workflow, original SHA/ref, execution repository,
status/conclusion and timestamps. Secondary executions use the same original-repository stream;
the `execution_repository` field disambiguates run identifiers across accounts. Job frames also carry job ID, step names/status/conclusions,
completed/total step counts and a link to the exact native Actions job logs. Central completion
frames link to the original repository's archive and mark it pending unless its delivery is
already known; a `logs` frame reports the mirror's complete/unavailable state. Failed relay
deliveries share the existing durable archive retry record. GitHub only delivers job lifecycle
updates, not a live raw log tail or each individual step transition. No raw logs or bearer tokens
are broadcast. The existing native/archived logs are authoritative.

The relay does not schedule Actions jobs or poll runners. Private, transferred and unregistered
origins are refused. A central run without a binding is held for resolution, not guessed from its
title. Unbound inboxes use bounded exponential backoff for up to 24 hours; new lifecycle events wake them sooner.
Overflow is marked with `inbox_gap`. The central deploy job registers its signed webhook using its existing OIDC identity.
