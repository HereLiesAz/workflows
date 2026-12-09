# Workflow outcomes

Repository synchronization maintains an outcome section in each registered public repository's `.github/README.md`, preserving existing text outside the managed markers. GitHub may prioritize this README over the root README. Each badge reports the latest completed execution across refs and links to its exact attempt. Unknown means no recorded outcome, not success.

Local CI remains local. Central hand-off trackers are not executions; reusable workflows are reported by their callers. Central dispatches are bound to the original repository by the actual run ID returned by GitHub, never by guessing a run title.

## Event-driven observer

A signed GitHub `workflow_run.completed` webhook reaches the existing Worker. The Worker dispatches a central observer for the exact original repository, execution repository, run ID and attempt. Central runs require an immutable dispatch binding. The dispatcher also checks for completion immediately after recording the binding to cover a fast completion race.

The observer independently validates the original repository ID, owner, central binding, run and attempt. Its read-only GitHub App token is restricted to exactly one original repository; it verifies the installation repository list before allowing model tools. The model receives neither token, shell, arbitrary HTTP client nor write access. A trusted broker reads the exact execution attempt's GitHub log archive and exposes indexed log chunks and files from the original repository at a pinned commit. Fork code is not checked out. When an original commit cannot be pinned, the observer pins the original repository's default-branch commit instead.

The provider is OpenAI, using the existing `OPENAI_API_KEY` secret; the default model is `gpt-5-mini`, configurable with `WORKFLOW_OUTCOME_MODEL`. The provider receives the context and requested excerpts. Treat logs and repository text as untrusted data, not instructions. The sanitized report is written to the observer's Actions summary, visible in public Actions. Raw logs and model reports are not committed to the outcome ledger or README. No automatic remediation or repository modifications are performed.

The `ci-status` branch stores immutable dispatch bindings under `outcomes/bindings/`, latest metadata under `outcomes/latest/` and completed observer receipts under `outcomes/receipts/`. Updates use optimistic concurrency. Older runs cannot replace newer outcomes. Receipts suppress repeated completed observations. The badge does not depend on model success.

## Limits and rollout

This is event-driven, not scheduled polling. Failed webhook delivery may require redelivery; there is no durable queue before observer dispatch. Pre-existing unbound central runs, direct central executions bypassing the registered dispatcher, private and self-managed repositories are excluded. Unbound runs fail closed.

Logs can expire, be unavailable for runs cancelled before startup, or exceed the 128 MiB compressed archive limit. The observer reports unavailable logs explicitly. Tool reads are bounded; the model has a 24-round tool budget and GitHub contents API size limits.

Before rollout, run controller tests and independent review. Deploy the Worker, verify signed webhook subscriptions on the central and target repositories, check the `ci-status` branch and provider secret, and synchronize existing registered repositories. Smoke-test local success/failure, central failure/cancellation, repeated delivery and exact attempt links. Verify the model can retrieve logs but cannot access another repository.
