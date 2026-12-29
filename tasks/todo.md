# Remaining implementation tasks

- [ ] Trigger a fresh Android Play Release on the overflow executor.
- [ ] Trigger Lunch Heir synchronization.


## Target workflow trackers must remain inert (2026-12-29)
- [x] Replace the legacy gateway-dispatching tracker generator in `scripts/sync_repository.py` with a minimal trigger-preserving hand-off job. The repository webhook is the only automatic dispatch transport; target trackers must not request OIDC, dispatch, poll or require `WORKFLOWS_GATEWAY_URL`. Controller validation [52503722940](https://github.com/HereLiesAz/workflows/actions/runs/52503722940) passed, including `test_release_centralization.py`.
- [ ] Verify the controller regression suite and let the target repository re-sync its managed tracker. Confirm the generated target file has no proxy marker or gateway dependency and that central commit statuses/check runs still report the real execution.
