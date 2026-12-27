# Build once, publish many

## Finding

Every push to a repository can start several central runs. Each run checks out the repo, sets up the toolchain
and compiles on its own machine; runs share nothing except caches and artifacts. Where two of those runs build
the same code, the second build is wasted compute.

Survey of the registry (active, push or pull-request triggered), 29 repositories have two or more such runs:

- Android Play release plus Android GitHub release: 24 repositories, run in parallel on every release push.
- Android release plus desktop release (sir-match-a-lot, illumera, morphont, Middleman, Guillotine): different
  stacks, shared Kotlin and Gradle compilation only through the Gradle cache.
- otherwise: build-dist, maven, npm and pypi publish each rebuild the same sources.
- illumera: web-deploy and originals-deploy both run the same Cloudflare deploy workflow.
- aive: Rust CI and the Android native build both compile the Rust workspace.
- Target CI repeats the unit tests the Play workflow runs, on the same commit.

## What already exists

`android-play-release.yml` can publish the GitHub release itself from the bundle it just built: profile key
`github_release_after_play` (`never`, `manual`, `always`) builds a signed universal APK with bundletool and
publishes a patch-grouped release. Three profiles set it, all to `manual`, and none is bound to a repository today.
For a repository whose two profiles build the same variant, setting it to `always` and retiring the separate GitHub workflow halves the Android compute.

`scripts/android_release_overlap.py` lists the candidates (report only):

~~~bash
python scripts/android_release_overlap.py
~~~

## Reusing the repositories' own CI builds

The target repository's CI runs on the same push, so why not take its artifacts? Not today, for these reasons.

- Nothing links a central release run to the CI run for the same commit. They start together, so the release
  cannot rely on CI having finished or passed.
- Of 23 target CI workflows that run Gradle, 11 upload artifacts, but only 7 build a release variant. The rest
  build debug variants, which cannot be signed for Play or published as a release.
- Signing keys live in the central runs. A CI artifact would have to be re-signed, which for an AAB means
  re-running the packaging anyway, and an APK signed by a different key breaks updates.
- A CI run's artifacts are readable only through the Actions API and expire (the default is 90 days).

It is still worth doing for the 7 repositories whose CI already builds the release variant. The release run
would find the CI run for its commit through the Actions API, wait for it to finish, require it to be green,
download the unsigned release artifact and sign it. That also removes the unit-test duplication, because a green
CI run is the test gate. The wait needs a time limit and a fallback to building, so a stuck CI never blocks a release.

## Why illumera is not the pilot

illumera's Play profile builds `:app:bundlePlay` (the `play` flavor), its GitHub profile builds
`:app:assembleRelease`. Different variants cannot share a build. Pick a pilot from the report's `mergeable` list.

## Checks before binding any repository

1. Same signing key and the same Gradle variant in both profiles (the report checks variant, not the keystore).
2. Asset name (profile key `github_release_asset_name_mode`: `simple`, `normalized`, `app-v-version`): Play's release names the file `<app>-<version>.apk`; the GitHub workflow's `asset_name_mode` may
   differ. The Worker's `/download/<repository>` route and any updater read these names.
3. Tag and release semantics: both use the patch-grouped release action; confirm `prerelease` and `make-latest`.
4. The GitHub release must not wait on a Play quota deferral. Today a deferred Play publish sets
   `PUBLISH_GITHUB_RELEASE=false`, so the combined run would skip the release too.
5. `release_when` and tag-only repositories keep their own GitHub workflow.

## Steps

- [x] Survey overlapping runs and write `scripts/android_release_overlap.py` with a regression test.
- [ ] Pick one `mergeable` repository and verify the five checks above against its last release.
- [ ] Set `github_release_after_play: always` for it, retire its GitHub workflow, run one release, diff the assets.
- [ ] For the 7 repositories whose CI builds a release variant, design CI-artifact reuse (find the run, wait, require green, download, sign) with a build fallback.
- [x] Decouple the GitHub release from the Play quota deferral (check 4): profile key `github_release_on_play_defer`.
- [ ] Roll out to the remaining `mergeable` repositories, a few at a time.
- [ ] Separate follow-ups: web-deploy and originals-deploy for illumera, the otherwise publish family, Rust compile sharing for aive.

## Prerequisites built (opt-in, defaults unchanged)

- `github_release_asset_name_mode`: `normalized` makes the Play-derived release publish `<app>-<version>-release.apk`, the
  name the separate GitHub workflow uses today (lamplight: `Lamplight-0.1.67.68-release.apk`).
- `github_release_on_play_defer`: `true` keeps the GitHub release when Play defers for its daily save quota, and the
  release notes then say the Play save is pending.

A candidate is bound by setting both keys plus `github_release_after_play: always` in its Play profile and retiring its GitHub release workflow.
