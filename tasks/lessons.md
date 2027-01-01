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
- A target workflow may legitimately subscribe to both `push` and `pull_request`, producing two target events for the same SHA. Inspect `TARGET_EVENT_NAME`; do not globally deduplicate without checking that workflow's event semantics.

## 2026-12-24 — Do not close/reopen PRs to force validation

- Every PR commit can trigger a `synchronize` validation. Closing and reopening the PR triggers another `reopened` validation even when the head SHA is unchanged.
- PR #396 had four close/reopen cycles; duplicate `validate-controller` runs were cancelled before their steps by the existing concurrency rule. Do not change the workflow to hide this; batch edits and use the failed-job rerun action when a check needs repeating.
- Repository sync already batches central writes into one atomic commit and skips no-op writes. Keep its regression test; do not add another write layer.


## 2026-12-24 — Keep local Git test setup separate from Git commands

- The upstream-sync test helper `run()` always executes `git`; use `Path.mkdir()` for filesystem setup instead of passing shell utilities such as `mkdir` through it.
- Model the upstream and downstream branches with separate bare remotes. If both worktrees push to one bare remote, the target's test commit advances the upstream remote and makes the later upstream push non-fast-forward; the test no longer represents two independent branches.
- When a local merge regression fails, inspect the exact command and remote topology before changing the production merge policy.


## 2026-12-24 — Recheck webhook state before changing the Worker

- A prior generic registration failure is not proof that every target still needs diagnostics. Re-read manifests after the next scheduled sync and inspect archived status before planning a production Worker change.
- Treat archived repositories as intentionally excluded from webhook registration; do not try to repair a stale `worker_url_configured=false` flag on an archived repository.
- Verify the registered event set and a real gateway dispatch for the target repository before calling webhook onboarding complete.


## 2026-12-24 — Keep shell and jq variable namespaces distinct

- Inside a shell double-quoted argument, `$name` expands as a shell variable before `jq` runs. A `jq --arg name ...` declaration does not define that shell variable.
- Use the actual environment variable (for example `"${TARGET_RUN_ID}"`) when constructing shell strings; never expand jq's variable name as though it were a shell variable.
- Add regression assertions for generated shell steps that build status payloads; a successful workflow handoff is not proof the status-pending step ran.


## Central workflow target trackers are not dispatch proxies (2026-12-29)
- The registered repository webhook routes matching events to the central executor. A target tracker must preserve only the source workflow's name/triggers and run a short no-permission hand-off marker. Never copy an OIDC dispatch step, legacy gateway call, or polling loop into a tracker. Keep a regression asserting no `WORKFLOWS_GATEWAY_URL`, OIDC permission, `gh api`, or `curl` appears in generated tracker content.


## Build trackers from the registered source, not a proxy intermediate (2026-12-29)
- Even when the final output strips proxy dispatch steps, calling `build_proxy` to obtain trigger metadata still constructs the retired OIDC/gateway workflow and couples tracker generation to legacy code. Parse the registered source directly, preserve only its `name` and `on` contract, and emit the inert hand-off job. The release-centralization regression must exercise this direct path.


## Re-sync must recover the registry source behind a generated tracker (2026-12-29)
- A tracker is a generated view, not the registered source. On every subsequent sync, recognize `TRACKER_MARKER` and reload the original source from the manifest's `registry_source` before hashing, classifying or compiling. If it is treated as source, a routine re-sync can replace the registry contract with its own generated tracker. Test source recovery with a generated tracker fixture.


## A run listed as queued may be dead (2026-12-29)
- Ten runs from 2026-12-07 stayed `queued` with no jobs, and GitHub refused both cancel and force-cancel ("has not been queued yet"). With 10 primary slots, the capacity gate read them as a full pool and held every dispatch for its 10 minute maximum. Count waiting runs only within GitHub's 24 hour queue limit.

## 2026-12-30 — Android release test gates are profile-controlled

- The central Android APK and Play workflows skip `Run release tests` when the registered source profile omits `test_command`. A successful release build is not evidence that tests ran.
- For a repository with unit tests, set the same explicit test command on both APK and AAB source-hash profiles and add a controller regression assertion for both hashes.


- 2026-12-31: For centrally managed Java workflows, audit the registered source snapshot and its semantic profile override as well as the target tracker. Staged release-request JSON can independently override the runner JDK; keep those profiles aligned too.

- 2026-12-31: Do not grandfather a newly added second local CI workflow to silence the one-local-CI guard. If a CPU smoke workflow fits the reviewed central `ci-matrix` executor, move it centrally and retain its original event/path contract in an inert target tracker; keep target-specific write-back workflows local when their permissions require it.

- 2026-12-31: An Android compileSdk bump and the runner's installed SDK platform are separate requirements. When AAR metadata requires a minor API level, update the target module's compileSdk and explicitly install that matching platform in every centralized CI/release build leg that compiles it; do not assume the runner image's default platform is new enough.

- 2026-12-31: A target workflow's setup-java version is not the only authority for centralized releases. Audit `PURPOSE_PROFILES` by source hash as well as pending release-request JSON; an active semantic profile can silently override the source workflow's JDK.

- 2026-12-31: When adding a semantic purpose profile, anchor the insertion to the actual `PURPOSE_PROFILES` assignment and its closing brace, not a later helper-function marker that may close a different collection. Keep a source-hash regression assertion in `test_target_ci.py` so the profile remains discoverable.

- 2026-12-31: Any registry manifest change to a workflow's `status` or `ci` classification must regenerate `worker/src/event-consumers.js`; the event list can stay identical while the target-local CI ledger metadata changes.

- 2026-12-31: Editing a registered workflow source snapshot changes its digest. Update the registry manifest `source_sha256`, semantic workflow source-hash set, matching purpose-profile alias, and target tracker `central-source-sha256` together; the hardening test validates the whole chain.

- 2026-12-31: Do not leave a smoke workflow tied only to a deleted feature branch. Retarget it to a maintained branch or dispatch path, and update the registered source snapshot, manifest digest, semantic source-hash set, purpose-profile alias, and target tracker header as one change.

- 2026-12-31: A workflow reclassified as target-local must not retain a generated central executor. Remove the orphan executor rather than inventing an active manifest binding; the target-local workflow remains the source of CI truth.

- 2026-12-31: For PyTorch CPU-only CI, pin a wheel that is currently published on `https://download.pytorch.org/whl/cpu` for the selected Python version. A stale exact pin fails before the smoke starts; verify the index and update the registered workflow source hash, manifest, semantic profile alias, and target tracker digest together.

- 2026-12-31: Central dispatch honors the registered workflow's `paths` filters only when changed-file data is available. Release trackers must use positive source/build path filters, not `paths-ignore: version.properties` alone or an unfiltered `push`; otherwise unrelated tracker/doc pushes can publish app releases. Keep target tracker, central source snapshot, manifest digest, and semantic profile alias synchronized.

- 2026-12-31: A registered `ci-matrix` purpose profile can override the source workflow's `pre_command`. When changing a central workflow dependency, update both the source snapshot and the effective semantic profile, then assert the profile's final command in controller tests.

- 2026-12-31: When upstream and downstream edits overlap in shared application files, do not resolve by selecting either whole side. If an immediate history merge needs a temporary path quarantine, explicitly mark it temporary, preserve downstream behavior, then schedule a manual semantic merge and remove the quarantine before the next sync.

- 2026-12-31: If a project contains Kotlin but no Java sources and the installed CodeQL bundle does not support its Kotlin compiler version, do not disable Kotlin extraction inside the `java-kotlin` job: the Java extractor then sees no source and fails finalization. Omit `java-kotlin` from that project's language matrix, keep other language scans enabled, record the coverage gap explicitly, and re-enable Kotlin when a supported CodeQL bundle is available.

- 2026-12-31: When a centrally managed workflow is scheduled and manually dispatchable but needs immediate post-change verification, add a narrow push trigger for its own tracker file only. Keep the source snapshot, registry digest, semantic profile binding, target tracker triggers, and regression test in sync; avoid broad push triggers that would cause needless syncs or loops.

- 2026-12-31: A one-batch synthetic training smoke must export the guaranteed `head_last.pth`, not `head_best.pth`. With a tiny validation sample, ROC AUC can be undefined when the sample contains only one class; `best` then remains infinity and no best checkpoint is written. Keep the real best-checkpoint selection for full training, and use the last checkpoint only for pipeline/export smoke.

- 2026-12-31: When a registered workflow changes its artifact filename, update both the source snapshot and the resolved semantic profile command. A matching source digest does not guarantee the profile command stayed aligned; add a regression test that resolves the manifest's current source hash and compares both paths.

- 2027-01-01: PyTorch 2.9's `torch.onnx.export` requires `onnxscript` in addition to `onnx`. A CPU training smoke can pass through checkpoint creation and still fail at export if the dependency is omitted. Update the registered source workflow and effective `ci-matrix` `pre_command` together, then assert both dependency declarations against the manifest-resolved source hash.

- 2027-01-01: Serialized release queues need a job timeout longer than their maximum polling window. Keep the polling budget, job timeout, and a regression assertion in sync; otherwise a healthy queue can still fail while waiting for earlier releases.

- 2027-01-01: When dependency resolution backtracks to an older transitive package that lacks an API required by a newer exporter, pin the minimum compatible version explicitly in both the registered source and semantic CI profile. Add an import/attribute preflight so dependency drift fails before the expensive smoke stage.
