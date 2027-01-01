# Remaining implementation tasks

## Recent GitHub Actions failure audit (2026-12-25 through 2027-01-01)

Scope: audit all 220 failed central-executor runs in the seven-day window, group retries by workflow/target commit/root error, and repair confirmed active causes in the central controller and affected public target repositories. Do not treat a later successful retry as an unresolved defect. Do not rerun publishing workflows against stale target SHAs or change release credentials/secrets.

- [x] Read `tasks/lessons.md`, existing open tasks, workflow policy, outcomes and upstream-sync contracts before changing automation.
- [x] Inventory all 220 failed runs and group them by workflow name, commit and target.
- [x] Inspect representative failed job logs and identify failed steps, not merely failed workflow summaries.
- [ ] Reconcile every failed run against later completed attempts; mark recovered, still failing, cancelled/superseded, or externally blocked.
- [ ] Inspect current target-repository source and commit history for each unresolved application failure; avoid reapplying fixes already present on main.
- [ ] Fix confirmed active root causes in minimal, reviewable branches; preserve repository-specific release policy and Android compatibility.
- [ ] Add or update regression tests for controller, workflow/profile and application-code changes.
- [ ] Run the narrowest relevant tests/builds, then verify the affected central Actions workflows on current target SHAs.
- [ ] Verify that each distinct failure family has a successful current run or a documented external blocker; distinguish cancellation, queue contention and transient GitHub API failures from code defects.
- [ ] Update this tracker and `tasks/lessons.md` with verified outcomes and preventive rules.

Verification requirements:
- Central controller: Python compilation, workflow collection/hygiene audits, all wired regression scripts, and a successful `Validate controller` run.
- Target repositories: run the exact failing unit/build/test command where possible; confirm the corresponding central release/CI run succeeds on the repaired target SHA.
- Publication workflows: never retry an immutable package version that already exists; verify idempotent behavior or allocate a new valid version before publishing.
- Sync workflows: confirm no unsafe merge/push occurs on semantic conflicts; rerun only after the relevant branch/registry state is current.
- Final report: list run IDs grouped by root cause, commits/PRs, verification run IDs, and any remaining blocker.

- [~] Add GraffitiXR unit-test gates to both central APK/AAB release profiles (PR pending); then trigger a fresh Android Play Release on the overflow executor.
- [ ] Trigger Lunch Heir synchronization.


## Target workflow trackers must remain inert (2026-12-29)
- [x] Replace the legacy gateway-dispatching tracker generator in `scripts/sync_repository.py` with a minimal trigger-preserving hand-off job. The repository webhook is the only automatic dispatch transport; target trackers must not request OIDC, dispatch, poll or require `WORKFLOWS_GATEWAY_URL`. Controller validation [52503722940](https://github.com/HereLiesAz/workflows/actions/runs/52503722940) passed, including `test_release_centralization.py`.
- [x] Verify the controller regression suite and re-sync the target repository's managed tracker. Validation [52504544879](https://github.com/HereLiesAz/workflows/actions/runs/52504544879) passed after the direct-source refactor; sync [52504017803](https://github.com/HereLiesAz/workflows/actions/runs/52504017803) completed, and the target file has no proxy marker, OIDC permission or gateway dependency.
- [x] Confirm the central release's terminal outcome is reflected in the target commit status and Check Run. Central run [52504159692](https://github.com/HereLiesAz/workflows/actions/runs/52504159692) completed successfully, and Rifling commit `46097360f3aa89c0cbd875e14e6d1154ef476544` has a successful status and terminal Check Run pointing to that run.
- [x] Exercise another repository re-sync after adding tracker-marker source recovery. Sync [52505914333](https://github.com/HereLiesAz/workflows/actions/runs/52505914333) completed successfully; target commit `ba4e1b14a2239499cbe80060aa542717f5a7cf07` was written, the registry source hash remained `28da03bee80979b975e8dd8f5d9d278de59957a9b31e665638038b1bd48f426d`, and the generated target tracker stayed inert.


## JDK 21 runner standardization (2026-12-31)

- [x] Set Azphalt's registered CI, CodeQL and multi-platform release profiles to JDK 21.
- [x] Update the registered Azphalt workflow source snapshots, generated CI workflow, registry digests, semantic profile aliases, and target tracker headers.
- [x] Update Infinite Prompts' active Android GitHub Release profile and all staged Android/desktop release profiles to JDK 21.
- [x] Merge central workflow PR #417; controller validation, source-hardening checks, Worker event-consumer map checks, and purpose-profile tests passed.
- [x] Merge GraffitiXR PR #2265; all 12 SphereSLAM 0.29.1 verification hashes are committed, and GitHub Actions passed `:app:checkDebugAarMetadata` and `:app:testDebugUnitTest` with dependency verification enabled.
- [x] Centralize GraffitiXR's CPU-only distortion-head smoke workflow through the reviewed `ci-matrix` profile, eliminating the second local CI lane while retaining the PrunaSuperPoint branch-writing workflow locally.
- [x] Raise Azphalt's storefront compileSdk to API 37.2 and install that platform in its central CI and app-release build legs.
- [x] Merge Azphalt PR #415 after the API 37.2 Android metadata/compile verification workflow passed; verify the resulting central Android release builds.
- [x] Retarget the GraffitiXR distortion-head smoke to maintained `main`; the configured `distortion/pruna-backbone` branch no longer exists. Update the registered source snapshot, manifest digest, semantic profile mapping, and profile alias together.
- [x] Remove the orphaned `.github/workflows/azphalt-ci.yml` executor: Azphalt's manifest classifies `.github/workflows/ci.yml` as target-local, so no central CI executor is valid for it.
- [x] Regenerate `worker/src/event-consumers.js` so Azphalt's newly target-local `ci.yml` is recorded in the Worker CI-status ledger.
- [x] Merge GraffitiXR tracker PR #2266; central smoke dispatch reached `Prepare` but failed because the PyTorch CPU index no longer serves pinned `torch==2.8.0`.
- [x] Update the registered smoke source to `torch==2.9.1+cpu` and refresh its manifest digest and purpose-profile alias.
- [x] Align the `ci-matrix` profile's `pre_command` with the source snapshot; the first rerun exposed that the profile still overrode the source with `torch==2.8.0`.
- [x] Add a regression assertion for the effective `distortion-head-smoke` profile command.
- [ ] Merge the matching GraffitiXR tracker digest update and verify the CPU smoke plus ONNX artifact upload.

- [x] Narrow GraffitiXR Play/APK release triggers to Android source/build files so tracker-only workflow changes do not publish releases.
- [x] Narrow Azphalt multi-platform app-release trigger to storefront Compose app/workspace build inputs; ignore docs and retired generated output.


## Lunch Heir upstream sync conflicts (2026-12-31)

- [x] Preserve the three overlapping downstream files for the initial upstream history merge so backup, smart-folder and themed-icon behavior is not silently overwritten.
- [ ] After the history merge, manually reconcile upstream `LauncherDbMigration` and deck-install API changes with Lunch Heir's downstream behavior in `LawnchairApp.kt`, `ModelDbController.java` and `PackageUpdatedTask.java`.
- [ ] Remove the three temporary conflict-quarantine paths from the Lunch Heir `preserve_paths` profile and verify the next upstream sync.


## Azphalt CodeQL Kotlin 2.5 compatibility (2026-12-31)

- [x] Upgrade the central CodeQL action to v4.39.7 and retain JDK 21 as the Java toolchain baseline.
- [x] Omit `java-kotlin` from Azphalt's CodeQL matrix while CodeQL 2.27.7 cannot process Kotlin 2.5.0. Disabling only Kotlin extraction leaves no Java sources and fails with `no-source-code-seen`.
- [x] Keep Actions and JavaScript/TypeScript scanning enabled; do not mask failed analysis or claim Java coverage.
- [x] Add regression coverage and an explicit `skip_kotlin_scan` profile reason.
- [ ] Re-enable Kotlin after a supported CodeQL bundle is available, then verify a fresh Azphalt CodeQL scan.


## Lunch Heir upstream sync trigger (2026-12-31)

- [x] Add a path-filtered push trigger for changes to `.github/workflows/upstream-sync.yml`, retaining the daily schedule and manual dispatch.
- [x] Update the reviewed source, registry snapshot, manifest digest, semantic profile binding, regression test, and target tracker header together.
- [ ] Merge the inert target tracker update and verify the immediate central Upstream Sync run. Confirm the temporary three-file conflict quarantine preserves all downstream behavior.


## GraffitiXR distortion-head CPU smoke (2026-12-31)

- [x] Keep the smoke on the available CPU PyTorch 2.9.1 wheel.
- [x] Export `head_last.pth`, which `train.py` writes unconditionally; the tiny validation set may contain only one class, leaving AUC undefined and `head_best.pth` absent.
- [x] Add a controller regression test that checks the registered smoke source exports the guaranteed checkpoint and fails if it regresses to `head_best.pth`.
- [x] Fix the second stale checkpoint reference: the central semantic profile now exports `head_last.pth`, matching the registered source workflow.
- [x] Add a regression test that resolves the current manifest source hash and asserts the source and semantic profile agree on `head_last.pth`.
- [ ] Merge the profile fix, retrigger the central smoke, and verify the ONNX artifact upload plus OpenCV DNN parity.
