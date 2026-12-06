# Pinned assets and GitHub Pages (caller-local)

Two reusable workflows serve a static web application that ships a large, immutable, verified
binary dependency as ordinary Git blobs and publishes through GitHub Pages
([#242](https://github.com/HereLiesAz/workflows/issues/242)):

| Workflow | Does | Permissions it needs from the caller |
| --- | --- | --- |
| `.github/workflows/pinned-asset-vendor.yml` | Runs the repository's own vendoring command once, commits only the new files under the vendor path, pushes without force | `contents: write` |
| `.github/workflows/pages-actions-deploy.yml` | Installs, tests and builds one commit, refuses an output over its size limit, deploys only that output with `actions/deploy-pages` | `contents: read`, `pages: write`, `id-token: write` |

Both are **caller-local**: they run in the calling repository's own Actions context, with its
`GITHUB_TOKEN` and its `github-pages` environment, because a vendoring commit to that repository and
`actions/deploy-pages` cannot be done from here without a central write token. Neither takes a
secret, and neither accepts a target other than the repository it runs in. A dispatch in this
repository is refused by the preflight; the dispatch trigger exists for the
[policy contract](WORKFLOW_POLICY.md#admission-rules). For a central Pages deploy that pushes a Pages
branch instead, see `github-pages-deploy.yml`.

## Admission

A target installs one small caller and nothing else. The caller is admitted by its exact blob under
the target's name in `REPOSITORY_REVIEWED_WORKFLOW_BLOBS` (`scripts/sync_repository.py`), and its
reviewed text is kept in [`docs/callers/`](callers/). `scripts/test_pinned_assets_pages.py` checks
that every file there hashes to an admitted blob, grants permissions per job only, and pins each
reusable workflow by a commit whose copy is still current, so changing either workflow means
re-pinning and re-admitting each caller. Sync records the installed caller as `local` (it calls
workflows with outputs and deploys to `github-pages`, which central execution refuses).

To add a target:

1. copy a caller from `docs/callers/`, set the target's commands, paths and limits, and pin both
   workflows to the current commit on `main`;
2. add it as `docs/callers/<repository>-<name>.yml` and its `git hash-object` to
   `REPOSITORY_REVIEWED_WORKFLOW_BLOBS`, in one pull request here;
3. after that merges, commit the identical file to the target's `.github/workflows/`;
4. set the target's Pages source to **GitHub Actions** (Settings > Pages); `configure-pages` does
   not create or switch it.

## Vendoring

`pinned-asset-vendor.yml` takes `vendor_command`, `vendor_path`, `vendor_manifest` (a file inside
`vendor_path`), `commit_message`, optional `python_version`/`node_version`, `max_blob_bytes`
(default 99,000,000; GitHub refuses a file of 100 MiB) and `max_total_bytes` (default
1,900,000,000; GitHub refuses a push over 2 GiB). Its `sha` output is the commit to build from.

- **preflight**: the caller is the target, owned by HereLiesAz, public, on its default branch.
- **fetch** (`contents: read`): when `vendor_manifest` is already committed it reports "Already
  vendored" and stops; the command never runs again, so a pinned asset is never silently refreshed.
  Otherwise it runs the command, then refuses a change to any tracked file, any new file outside
  `vendor_path`, an ignored file under it, a symlink or special file, a file over `max_blob_bytes`
  and a tree over `max_total_bytes`. The new files go on as an artifact.
- **commit** (`contents: write`): runs none of the repository's code. It checks the archive again
  (only regular files under `vendor_path`, no path that already exists, the manifest present, the
  same size limits), unpacks it on the same commit, refuses to stage anything else, commits as
  `github-actions[bot]` and pushes without force, so a default branch that moved meanwhile rejects
  the push.

The integrity of the assets themselves (pinned revision, digests, chunk sizes) is the target
command's job; these checks only bound what it may commit.

A push made with `GITHUB_TOKEN` starts no other workflow, so the caller chains the Pages job on
`needs.vendor.outputs.sha` in the same run.

## Pages

`pages-actions-deploy.yml` takes `target_ref` (a full SHA on the default branch; empty builds the
run's commit), `node_version`, `python_version`, `install_command`, `test_command`,
`build_command`, `output_directory` and `max_bytes` (1 to 1,000,000,000, GitHub Pages' limit). Its
outputs are `page_url` and `site_bytes`.

- **build** (`contents: read`): checks that `target_ref` is on the default branch, runs install,
  test and build in that order (a failed test stops the deploy), then refuses an output with no
  `index.html`, a symlink, a hard link or a special file, or a published size over `max_bytes`
  (dotfiles other than `.well-known`, which `upload-pages-artifact` leaves out, are not counted).
  Uploads only `output_directory`.
- **deploy** (`pages: write`, `id-token: write`): runs no repository code; `configure-pages`, then
  `deploy-pages`, and writes the URL and the size actually published to the run summary.

## Callers

| Target | Caller | Notes |
| --- | --- | --- |
| HereLiesAz/infinite-prompts | [`infinite-prompts-pages.yml`](callers/infinite-prompts-pages.yml), installed as `.github/workflows/pages.yml` | Vendors the pinned LFM3 WebGPU checkpoint (`python scripts/model.py vendor` into `vendor/lfm3`), then builds `dist` with Node 22 and Python 3.12 under a 1,000,000,000-byte limit. Uses `npm install --ignore-scripts` until the target has a lockfile; switching to `npm ci` is a new caller blob. |
| HereLiesAz/convey, HereLiesAz/convey-web | [`azrienoch-vendor.yml`](callers/azrienoch-vendor.yml), installed as `.github/workflows/vendor-azrienoch.yml` | Vendor-only (no Pages job). Commits the Azrienoch font release pinned in the target's `fonts/azrienoch.pin.json` (release tag and SHA-256 of each asset, checked by the target's `scripts/vendor-azrienoch.mjs`) under `vendor/azrienoch`, once. To move to a newer release, change the pin and delete `vendor/azrienoch` in one commit: with the manifest absent the vendoring runs again. The font's own releases are built and published by the central registry from HereLiesAz/azrienoch. |
