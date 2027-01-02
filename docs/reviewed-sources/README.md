# Reviewed target sources

Each file here is the exact text of a workflow a target repository installs so the central controller can bind it. Admission is by sha256 of the file (`scripts/semantic_catalog.py`, `SEMANTIC_WORKFLOWS[...].source_hashes`, with the run profile in `PURPOSE_PROFILES`). The trigger in the file is the contract; the central workflow does the work, and sync replaces the target file with a tracker.

| File | Target | Central workflow |
| --- | --- | --- |
| `otherwise-publish-npm.yml` | `HereLiesAz/otherwise` | `node-package-publish.yml` |
| `otherwise-publish-pypi.yml` | `HereLiesAz/otherwise` | `python-package-publish.yml` |
| `otherwise-publish-kotlin.yml` | `HereLiesAz/otherwise` | `maven-package-publish.yml` |
| `infinite-prompts-desktop-release.yml` | `HereLiesAz/infinite-prompts` | `multi-platform-app-release.yml` |
| `hereliesaz-magisk-installer-artifact-github-release.yml` | `HereLiesAz/hereliesaz-magisk-installer` | `artifact-github-release.yml` |
| `rifling-android-github-release.yml` | `HereLiesAz/rifling` | `android-github-release.yml` |
| `aive-android-github-release.yml` | `HereLiesAz/aive` | `android-github-release.yml` |
| `aive-desktop-release.yml` | `HereLiesAz/aive` | `multi-platform-app-release.yml` |
| `lunchheir-upstream-sync.yml` | `HereLiesAz/lunchheir` | `upstream-sync.yml` |
| `lunchheir-android-github-release.yml` | `HereLiesAz/lunchheir` | `android-github-release.yml` |

Changing a file here changes its hash: update the catalog in the same pull request.

## python-package-publish

Builds each directory in the profile's `package_dirs` (dependencies first) with `python -m build`, checks it with `twine check`, and uploads with `--skip-existing` so a retry is safe. Upload uses PyPI trusted publishing only: the run's OIDC identity is exchanged for a short-lived upload token, so no long-lived PyPI token exists. On pypi.org, each project needs a trusted publisher naming this repository, the workflow file `python-package-publish.yml`, and the environment named after the target repository (for `HereLiesAz/otherwise`: `otherwise`). For a project that does not exist yet, register a pending publisher.

The workflow discovers the OIDC audience from the configured index's `/_/oidc/audience` endpoint before requesting an identity token. For PyPI this is `pypi`, not `pypi.org`; a missing audience or rejected exchange fails before any distribution is uploaded.

## Rifling Android GitHub Release

Manual release trigger only. The existing central Android GitHub Release executor allocates the version, builds :app:assembleRelease with JDK 21 and Android SDK 37, injects signing arguments and publishes the APK using the shared patch-grouped release contract. The target-named central environment must provide KEYSTORE_RAW, KEYSTORE_PASSWORD, KEY_ALIAS and KEY_PASSWORD. Signing credential presence and a successful release have not yet been verified. Install the exact reviewed source in the target only after catalog admission, then run the normal repository sync dry run and real sync.

## Infinite Prompts desktop release

The exact reviewed trigger uses the existing multi-platform executor, with canonical shared Android/desktop version allocation and patch-grouped release. The standalone desktop project builds with the repository's Android Gradle wrapper using `-p desktop`, tests before packaging on Linux, Windows, and both macOS architectures, and passes the full allocated version to `versionNameOverride`. Partial builds do not publish. Native launch and signing/device acceptance still require the target repository's release review; catalog admission does not establish that a package has passed.


## Az Release Updater Magisk module

The reviewed `v*` tag trigger uses the existing generalized Artifact GitHub Release executor. The profile checks that the tag version (without the leading `v`) exactly matches `version=` in `magisk-module/module.prop`, archives the **contents** of `magisk-module/` so `module.prop` and `META-INF/com/google/android/update-binary` are at the ZIP root, verifies ZIP integrity and both required root entries, then publishes `Az-Release-Updater-<version>.zip` as a non-prerelease GitHub Release asset titled with the `Az Release Updater` prefix. It reuses the central `GH_TOKEN`; no target release secret or repository-local publisher is introduced. A published ZIP confirms packaging and release delivery only; flashing and in-place upgrade behavior remain separate device-acceptance checks. Only `v*` tag pushes publish; ordinary branch pushes do not create releases.


## The Aive GitHub release (Android APK and desktop installers)

Two reviewed triggers (`aive-android-github-release.yml`, `aive-desktop-release.yml`), each a push to `main` plus a manual run, replace the release half of aive's former `multiplatform.yml` ("Build and Deploy"). Neither is CI: tests belong to the central `ci-validation.yml` bindings (`android-ci.yml`, `rust.yml`).

- **One version, one Release.** Both runs allocate through the version contract with the push's delivery as the trigger id, so they share one `MAJOR.MINOR.PATCH.BUILD` (and the Play run for the same push, `android-play-release.yml`, shares it too). Each calls `patch-grouped-release`: the exact tag is `0.104.13.3794`, the grouped tag and Release `0.104.13`, titled `The Aive 0.104.13`, a prerelease (aive is `0.x`, as `0.92` is). Because the allocator advances PATCH for every new allocation, each merge to `main` gets its own `MAJOR.MINOR.PATCH` Release holding the APK, `.deb`, `.msi` and `.dmg`. The Releases `0.92`, `0.91` and `0.60` were grouped by `MAJOR.MINOR` by the old action; nothing here touches, migrates or renames them. No `0.104.x.y` Release exists yet, so there is nothing to migrate.
- **Android.** `android-github-release.yml` builds `:androidApp:assembleGithubRelease` with `-Papp.versionCode` (one more than the larger of `version.properties` and what Google Play has accepted for `com.hereliesaz.aive`) and `-Papp.versionName`. Signing uses aive's own `.github/actions/android-keystore`, checked out at the SHA (`project_keystore_action`), fed by the `aive` environment's `KEYSTORE_PRIVATE`/`KEYSTORE_RSA`, `KEYSTORE_PUBLIC`, `KEYSTORE_CHAIN`, `KEYSTORE_PASSWORD`, `KEY_ALIAS`, `KEY_PASSWORD` and the pinned fingerprints `KEYSTORE_SHA256`/`KEYSTORE_SHA1`/`KEYSTORE_OWNER`, all catalog names. Where the environment has no `KEYSTORE_SHA256`, the profile's `signing_sha256` (the certificate of the APKs already released) is the pin. The action fails when the rebuilt certificate differs from the pin, so a release is never signed with the wrong key. The installed app finds its update by the asset name `TheAive-<version>-android.apk`, which `asset_name_mode: template` produces.
- **Desktop.** `multi-platform-app-release.yml` builds `packageDeb`, `packageMsi` and `packageDmg` from `:desktopApp` on one runner of each system, tests on Windows and macOS first, and publishes `TheAive-<version>.deb|msi|dmg` only when all three build (`allow_partial: false`). The desktop update check reads those names.
- **Terminal programs.** The same legs pack `aive` and `aive-cli` with their own Java runtime (`:cliApp:standaloneCli`), start them once, and add `aive-cli-<version>-<system>.tar.gz`. The Linux leg also packs the Termux (ARM64 Android) archive (`:cliApp:termuxCli`). An archive that fails to build is left out with a warning; the installers still publish. aive's install scripts and npm package find them by those names.
- **Google sign-in.** The `aive` environment's optional `GOOGLE_DESKTOP_CLIENT_ID`/`GOOGLE_DESKTOP_CLIENT_SECRET` go into the installers and `GOOGLE_ANDROID_CLIENT_ID` into the APK and the Play bundle. Unset, the build offers no Google sign-in.
- **Google Play and Pages are not here.** Play stays in `android-play-release.yml`. The GitHub Pages deploy is caller-local by design (see [Pinned assets and GitHub Pages](../PINNED_ASSETS_PAGES.md)) and is not part of either profile.


## Lunch Heir upstream synchronization

The reviewed trigger schedules a daily sync at 05:23 UTC and also supports manual dispatch. Its purpose profile merges LawnchairLauncher/lawnchair:16-dev into HereLiesAz/lunchheir:16-dev using a real two-parent merge commit.

The synchronizer preserves .github/workflows/, .github/workflow-request.yml, version.properties and .version-state.json. It never imports upstream workflow automation or overwrites Lunch Heir's version contract. Conflicts inside preserved paths resolve in favor of Lunch Heir; conflicts in application/source paths abort the merge and push nothing. The central commit status and Check Run report success or failure, so target Issues do not need to be enabled.

A successful source merge pushes normally to 16-dev. The target's existing Android GitHub Release workflow remains the sole APK publisher and builds its configured assembleLawnWithQuickstepGithubRelease variant when any non-documentation source, resource or build file changes. The reviewed trigger excludes Markdown/docs, the fork's workflow handoffs and version-contract state, so registry updates and the publisher's own version commit cannot recursively trigger another build. The Lunch Heir release purpose profile publishes versioned patch-grouped releases as full releases, and the newest one is marked latest. The app's existing updater checks its own repository releases and selects the newest four-part APK asset, including prereleases. This sync does not create a competing release pipeline.
