# Worker security notes

## Remote-run callback tokens

`/remote-run/start` issues an HMAC token that remote compute (for example Kaggle) presents to
`/remote-run/callback` when it finishes. Tokens default to 4 hours and are capped at 8 hours
(`callback_ttl_seconds` in a purpose profile; larger requests are clamped). Each token carries a
random `jti`.

The `REMOTE_RUN_REGISTRY` Durable Object binding is mandatory in the deployed Wrangler config.
It serializes callback claims and registry updates, so concurrent presentations of the same token
cannot both enter finalization. A callback reserves its `jti` with a short processing lease; a
validation or rejected-dispatch failure releases that lease so a corrected retry can proceed. Once
the finalizer dispatch succeeds, the latest-run record is marked reported and the `jti` is marked
used in one serialized storage operation. A used or currently-processing token receives `409`.

### Superseded runs

A rerun or retry for the same target commit uploads to the same SHA-derived kernel and reports the
same commit status. `/remote-run/start` records the latest run for each status (key
`remote-run-latest:<target repository>:<check SHA>:<workflow path>`): the central run id and attempt,
taken from the caller's verified OIDC token, plus the issued token's `jti` and expiry. The registry
serializes this comparison with writes. A callback whose token is not the recorded one, from a run
that is not newer, is refused with `409` before finalizer dispatch, so a late result from an older
run cannot overwrite the newer run's status. A start for a run older than the recorded one is
refused with `409` too. A newer start is also deferred with `409` while the previous callback holds
an active finalization lease, preventing the old finalizer from racing a new run. The record lives
two days past its token's expiry, so a late callback still finds it.

### Runs that never report

A kernel that is killed (timeout, out of memory), never starts, or exhausts its callback retries
never calls back, and the commit status would stay pending. The Worker's hourly cron (`17 * * * *`,
`triggers` in `wrangler.jsonc`) lists the `remote-run-latest:` records and, for each still pending
ten minutes after its token expired, dispatches `remote-run-result.yml` with
`remote_state: failure` and the description "No result before the run's token expired." (no
release is published). A record is marked `reported` when its callback is accepted and `expired`
once the sweep has failed it, so neither is touched again; a dispatch that fails leaves it pending
for the next hour. The registry's expiry and state updates are serialized with concurrent callbacks
and newer starts. The hourly sweep also removes expired single-use token keys so the registry does
not accumulate one record per callback indefinitely.

The processing lease is ten minutes. If a Worker instance stops while a callback is in flight, a
retry is refused during that lease and may be attempted again after it expires. The GitHub dispatch
and local registry write are separate systems, so an ambiguous network failure after GitHub accepts
a dispatch can still require inspecting the finalizer run before replaying a callback.

## Webhook de-duplication

With a `WEBHOOK_SEEN` KV namespace bound, `/webhook` accepts a given signed body once per day. The
key is the SHA-256 of the body, not the `X-GitHub-Delivery` header, which the signature does not cover.
KV has no compare-and-swap, so this stops replays and floods, not races, and a body is claimed before it
is dispatched. Independently of this optional KV binding, the per-origin Durable Object atomically records accepted routing envelopes and their signed-body digest for 24 hours. Lifecycle and archive processing also preserve exact run/attempt identity.

The remote-run callback token is reserved atomically by `REMOTE_RUN_REGISTRY`; malformed requests and rejected finalizer dispatches release the lease, while a successful dispatch marks the token used with the reported run record.

## Error bodies

GitHub API failures are written to the Worker log; callers see only `GitHub API failed (<status>)`.

## Runnerless webhook routing

The deployment generator validates each active binding using the same policy and declared-input
contract as the Python dispatcher. A signed repository event is accepted only for its registered
immutable owner and repository. The direct planner compares the live manifest and source, policy,
and destination Git blob identities with the compiled catalog; a mismatch uses the existing
authoritative gateway rather than stale permissions or input contracts. Fork PRs never enter
central secret-bearing executors. The queue namespace is an internal Durable Object binding, not
a public API. The signed-body digest and envelope are written together before acknowledging
ingress. No webhook-supplied executor path is accepted.

Dispatch intent is durable before any executor POST. Confirmed 404/429 refusals can be retried;
an ambiguous response is quarantined instead of risking duplicate publication. Inspect Worker
logs and the repository Durable Object's `failed:` keys (seven-day retention) before replaying
an uncertain event. Failed outcome-binding writes retry independently. Normal direct routing never
starts an Actions intermediary; manual, scheduled and stale-contract compatibility routes retain
the legacy dispatcher.

## Secondary executor isolation

Only the exact public `Azcamehere/workflows-overflow` repository (ID 1504479950, owner ID 178749432)
is eligible, and it cannot enter the origin event router or registry. Its dedicated lifecycle
webhook uses an independently derived signing secret and accepts only run/job events and pings;
the main controller deploy's OIDC identity is required to register it. Its GitHub App token is
narrowed to the one executor repository with Actions, contents-read and webhooks permissions.
Original-repository writes still use the primary installation. The secondary is opt-in (enabled in the commissioned deployment), accepts
any registered target workflow outside the controller-only set (`CONTROLLER_ONLY` in `execution-pools.js`) and must match that workflow's reviewed primary blob,
pass webhook/Actions checks, and have the workflow active before selection.
The exact selected commit is bound to its resulting run, so a changed fork cannot
obtain credentials or report as an admitted run. OIDC permits only bound, in-progress
secondary attempts of the bound workflow to mint one-origin installation tokens with predefined
commit-status or SARIF permissions; no key or general-purpose token is copied.
Target builds run without OIDC; only isolated status and SARIF-upload jobs can obtain these tokens. Unknown executor state
falls back before any dispatch POST. Never synchronize the entire primary workflow directory into the fork. See [setup](SECONDARY_EXECUTOR.md).
