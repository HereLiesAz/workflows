# Automatic upstream synchronization

The central `.github/workflows/upstream-sync.yml` workflow executes a reviewed repository
purpose profile. The target repository retains a small tracker with its original schedule;
the central workflow performs the actual synchronization. Lunch Heir's tracker remains
scheduled daily at `23 5 * * *` and targets `HereLiesAz/lunchheir:16-dev` from
`LawnchairLauncher/lawnchair:16-dev`.

## Merge contract

1. Check out the target at the exact event SHA and require a clean worktree.
2. Fetch the current target branch and refresh a stale queued event only when its SHA is an ancestor of the current target
   head. The checkout fast-forwards to that head before merging; rewritten/diverged target
   history is rejected. No target work is discarded.
3. Fetch the configured upstream branch and calculate the merge base from the two fetched
   tips. Unrelated histories are rejected.
4. Ask Git for a genuine `--no-ff` three-way merge. Clean merges, including independent
   edits to the same file, are retained as Git combines them.
5. Apply only the explicit path policy to remaining conflicts:
   - `preserve_paths`: downstream-owned paths. Restore the complete path from the target
     parent, including upstream-only additions beneath a protected directory.
   - `upstream_paths`: upstream-owned paths. Accept the upstream side for conflicts.
   - `append_only_paths`: use the additive resolver only when both sides retain the
     exact merge-base content as a prefix and add distinct, non-duplicated lines. Edits,
     deletions, binary content and overlapping additions are rejected.
   - Every other conflict is a semantic conflict. Abort and report its exact path.
6. Create one merge commit with target as first parent and upstream as second parent.
   Verify both parents and every declared ownership path before pushing.
7. Push normally, without force. A concurrent update makes the push fail. On verification
   or push failure, discard the unpushed merge and restore the target checkout so a retry
   starts cleanly.

The policy is intentionally conservative. Git can safely combine non-overlapping changes
in shared source; a conflict in shared application behavior is not solved by choosing
`ours` or `theirs`. Add a path-specific rule only when ownership or additive semantics
are explicit and tested. Otherwise, report the conflict for a deliberate code-level merge.

## Lunch Heir ownership

The daily sync remains scheduled, and a push that changes only `.github/workflows/upstream-sync.yml` now triggers an immediate central sync. This gives tracker/profile changes a deterministic verification path without syncing on ordinary application pushes; the sync commit does not touch the protected tracker, so it cannot loop.

The purpose profile protects:
- `.github/workflows/`, `.github/workflow-request.yml`, `version.properties` and
  `.version-state.json` (central automation, release configuration and version contract);
- branding assets and launcher icon variants;
- `docs/lunchheir/` and the Lunch Heir `README.md`;
- downstream-only daily backup, group/folder and smart-folder implementation files and
  their focused regression tests.

Shared files such as `LawnchairBackup.kt`, `CreateBackupViewModel.kt`, launcher folder
and database classes, and shared string resources are not blanket-preserved. Git merges
them when edits do not overlap; unresolved overlaps stop synchronization. Lunch Heir's
profile disables Git directory-rename auto-relocation: when upstream moves its common
folder gesture sources into `gestures/folder`, downstream-only Kotlin files remain under
their original `folder` path (their declared package remains `app.lawnchair.folder`).
This avoids false conflicts and does not choose either side for shared files.

### Temporary shared-file conflict quarantine

The current `16-dev` merge reports semantic conflicts in:
- `lawnchair/src/app/lawnchair/LawnchairApp.kt` (downstream WorkManager, smart-folder refresh and WebSnapshot scheduling versus upstream lifecycle/recents changes);
- `src/com/android/launcher3/model/ModelDbController.java` (downstream backup database migration versus upstream `LauncherDbMigration`);
- `src/com/android/launcher3/model/PackageUpdatedTask.java` (downstream smart-folder filing and themed-icon behavior versus upstream deck-install API changes).

For this one history merge, the profile explicitly preserves those three downstream files so their behavior is not silently discarded. This is a quarantine, not permanent ownership: after the upstream history is merged, manually reconcile the upstream migration and deck API changes into the downstream behavior, then remove all three paths from `preserve_paths`. Do not leave shared core files permanently frozen at old upstream revisions.

## Tests and operations

Run the integration suite with:

```bash
python scripts/test_upstream_sync.py
```

The tests use temporary local Git repositories and cover clean and non-overlapping
three-way merges, downstream/upstream ownership, append-only combination, semantic
conflict rejection, no push after failure, two-parent commits, stale-event retry and
idempotency. The controller validation workflow also runs the Python test suite.

Inspect the central **Upstream Sync** run and its target commit status/Check Run for the
actual result. A green tracker is only a hand-off; it is not proof of synchronization.
The central run summary records the merge base, upstream SHA, merge SHA and path policy.
