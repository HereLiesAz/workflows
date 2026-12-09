# Workflow outcomes

Repository synchronization maintains an outcome section in each registered public repository's `.github/README.md`, preserving existing text outside the managed markers. GitHub may prioritize this README over the root README. Each badge reports the latest completed execution across refs and links to its exact attempt. Unknown means no recorded outcome, not success.

Local CI remains local. Central hand-off trackers are not executions; reusable workflows are reported by their callers. Central dispatches are bound to the original repository by the actual run ID returned by GitHub, never by guessing a run title.

## Event-driven reporting

A signed GitHub `workflow_run.completed` webhook reaches the existing Worker. The Worker dispatches a deterministic reporter for the exact original repository, execution repository, run ID and attempt. Central runs require an immutable dispatch binding. The dispatcher also checks for completion immediately after recording the binding to cover a fast completion race.

The reporter independently validates the original repository ID, owner, central binding, run and attempt. Its GitHub App installation token covers exactly one original repository and has contents/read, actions/read and checks/write permissions. No coding agent is created or invoked. No model provider or model API credential is required.

Local workflows already have native GitHub results and logs. For central runs the reporter posts a separate terminal Check Run on the original commit, carrying GitHub's exact conclusion and links to the exact central run attempt and full log archive. Existing check contexts and failure summaries remain intact. Integrations can subscribe to Check Run events or inspect the results on demand. Automatic notification delivery to a particular coding agent depends on its integration.

Full central logs remain in the execution repository. The links do not grant additional access; an integration restricted to original-repository APIs may need a separate mechanism for reading those logs. No logs are duplicated into Git history or sent to a model by this reporter.

The `ci-status` branch stores immutable dispatch bindings under `outcomes/bindings/`, latest metadata under `outcomes/latest/` and completed reporting receipts under `outcomes/receipts/`. Updates use optimistic concurrency. Older runs cannot replace newer outcomes. Receipts suppress repeated completed reports.

## Limits and rollout

This is event-driven, not scheduled polling. Failed webhook delivery may require redelivery; there is no durable queue before reporter dispatch. Pre-existing unbound central runs, direct central executions bypassing the registered dispatcher, private and self-managed repositories are excluded. Unbound runs fail closed. Logs are subject to GitHub permissions, availability and retention.

Before rollout, run controller tests and independent review. Deploy the Worker, verify signed webhook subscriptions on the central and target repositories, check the `ci-status` branch and original-repository App permissions, and synchronize existing registered repositories. Smoke-test local success/failure, central failure/cancellation, repeated delivery and exact attempt links.
