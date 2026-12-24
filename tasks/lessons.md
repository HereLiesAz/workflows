# Lessons

Rules written after corrections. Read before changing controller workflows or repository sync.

## 2026-12-24 — Batch multi-file controller mutations

- Do not use one `update_file` call per file for a multi-file controller change. Each call creates a separate commit and push, which can trigger another `validate-controller` run. Build one Git tree and one commit for the complete change.
- Compare desired file content before writing; no-op writes must not create commits or validation runs.

## 2026-12-24 — Disabled workflows are not restoration candidates by default

- Before restoring a file from `.github/disabled-workflows/`, compare it with `CONTROLLER_ONLY`. All 14 current disabled files are controller-only, including `version-contract-sync.yml` and `kaggle-session-diagnostics.yml`; keep them disabled.
- Align only registered target workflows. Verify exact Git blob equality with primary before expecting secondary routing.

## 2026-12-24 — Distinguish target event data from executor run metadata

- `run.head_sha` in the overflow repository is the executor workflow repository's commit, not the target repository commit. Read `TARGET_SHA`, `TARGET_REF_NAME`, and `TARGET_EVENT_NAME` from the run logs.
- A PR branch update can emit both `push` and `pull_request` events with the same target SHA. Deduplicate before dispatch so one event does not start a run that concurrency immediately cancels.
