# Remaining implementation tasks

- [ ] Trigger a fresh Android Play Release on the overflow executor.
- [ ] Trigger Lunch Heir synchronization.


## Target workflow trackers must remain inert (2026-12-29)
- [x] Replace the legacy gateway-dispatching tracker generator in `scripts/sync_repository.py` with a minimal trigger-preserving hand-off job. The repository webhook is the only automatic dispatch transport; target trackers must not request OIDC, dispatch, poll or require `WORKFLOWS_GATEWAY_URL`. Controller validation [52503722940](https://github.com/HereLiesAz/workflows/actions/runs/52503722940) passed, including `test_release_centralization.py`.
- [x] Verify the controller regression suite and re-sync the target repository's managed tracker. Validation [52504544879](https://github.com/HereLiesAz/workflows/actions/runs/52504544879) passed after the direct-source refactor; sync [52504017803](https://github.com/HereLiesAz/workflows/actions/runs/52504017803) completed, and the target file has no proxy marker, OIDC permission or gateway dependency.
- [x] Confirm the central release's terminal outcome is reflected in the target commit status and Check Run. Central run [52504159692](https://github.com/HereLiesAz/workflows/actions/runs/52504159692) completed successfully, and Rifling commit `46097360f3aa89c0cbd875e14e6d1154ef476544` has a successful status and terminal Check Run pointing to that run.
- [ ] Exercise another repository re-sync after adding tracker-marker source recovery. Confirm the registry source hash remains unchanged and the generated target tracker stays inert.
