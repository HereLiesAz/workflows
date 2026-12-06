# Workflow purpose audit

This report groups active workflows by **what they accomplish**, not by filename, repository, or implementation hash.

- Active centralized workflows: **95**
- Live workflows audited: **258** (including 163 local and 0 blocked)
- Purpose groups: **45**
- Manual-review workflows: **13**
- Same-repository/same-purpose groups: **34**

## Purpose groups

| Purpose | Workflows | Repositories | Source variants | Effects |
| --- | ---: | ---: | ---: | --- |
| `release-other` | 47 | 25 | 47 | — |
| `github-pages-deploy` | 39 | 38 | 24 | pages-deploy, repository-visibility |
| `android-build-and-github-release` | 37 | 30 | 33 | android-build, artifact-upload, github-release, huggingface-publish, lint, tests |
| `pull-request-labeling` | 21 | 21 | 8 | labeling |
| `ci-validation` | 14 | 10 | 14 | artifact-upload, lint, tests |
| `needs-manual-review` | 13 | 9 | 13 | — |
| `android-build` | 10 | 9 | 10 | android-build, artifact-upload |
| `wasm-ci` | 9 | 7 | 8 | android-build, artifact-upload, desktop-build, pages-deploy, repository-visibility, tests, wasm-build |
| `jules-issue-automation` | 8 | 8 | 8 | — |
| `artifact-build` | 4 | 4 | 4 | artifact-upload |
| `dependency-graph-submission` | 4 | 4 | 4 | — |
| `android-ci` | 3 | 3 | 3 | android-build, artifact-upload, lint, tests |
| `android-publish-google-play` | 3 | 3 | 3 | android-build, artifact-upload, google-play |
| `contribution-guideline-review` | 3 | 3 | 3 | — |
| `gemini-issue-triage` | 3 | 3 | 3 | — |
| `gemini-task-dispatch` | 3 | 3 | 3 | — |
| `jules-agent` | 3 | 3 | 3 | jules-agent |
| `azp-sign-release` | 2 | 1 | 2 | azp-model-release, azp-sign, github-release |
| `build-cache-clear` | 2 | 2 | 2 | artifact-upload, cache-clear, tests |
| `java-gradle-ci-and-dependency-submission` | 2 | 2 | 1 | — |
| `jules-branch-automation` | 2 | 2 | 2 | — |
| `maven-publish` | 2 | 2 | 2 | maven-publish |
| `repository-visibility-policy` | 2 | 2 | 2 | artifact-upload, repository-visibility |
| `android-multichannel-release` | 1 | 1 | 1 | android-build, github-release, google-play |
| `antigravity-issue-triage` | 1 | 1 | 1 | — |
| `antigravity-task-dispatch` | 1 | 1 | 1 | — |
| `build-other` | 1 | 1 | 1 | — |
| `code-security-scan` | 1 | 1 | 1 | codeql |
| `data-deduplication` | 1 | 1 | 1 | — |
| `data-enrichment` | 1 | 1 | 1 | — |
| `desktop-build-and-github-release` | 1 | 1 | 1 | artifact-upload, desktop-build, github-release |
| `github-release` | 1 | 1 | 1 | github-release |
| `huggingface-publish` | 1 | 1 | 1 | huggingface-publish |
| `issue-reminder-automation` | 1 | 1 | 1 | — |
| `jules-branch-auto-merge` | 1 | 1 | 1 | jules-auto-merge |
| `jules-security-remediation` | 1 | 1 | 1 | — |
| `live-runtime-verification` | 1 | 1 | 1 | — |
| `multi-platform-app-release` | 1 | 1 | 1 | android-build, desktop-build, github-release, tests |
| `multi-target-app-release` | 1 | 1 | 1 | android-build, github-release, python-executable |
| `npm-publish` | 1 | 1 | 1 | npm-publish |
| `painting-removal` | 1 | 1 | 1 | file-server-deploy |
| `pull-request-audit` | 1 | 1 | 1 | glee-audit |
| `registry-catalog-sync` | 1 | 1 | 1 | artifact-upload, vercel-deploy |
| `theater-bake` | 1 | 1 | 1 | file-server-deploy |
| `vercel-deploy` | 1 | 1 | 1 | vercel-deploy |

## Same repository, same purpose

### HereLiesAz/BluSnu — `android-build-and-github-release`
- `.github/workflows/build-release.yml` — On-Demand Release Build
- `.github/workflows/merged-build.yml` — Merged Build (Debug)

### HereLiesAz/CleanUnderwear — `android-build-and-github-release`
- `.github/workflows/android-ci.yml` — Android CI
- `.github/workflows/merged-build.yml` — PR Verification & Merge Release

### HereLiesAz/CleanUnderwear — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/Click — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/CueDetat — `android-build-and-github-release`
- `.github/workflows/android-ci.yml` — Android CI
- `.github/workflows/android_debug_apk_release.yml` — Merged Build & Release
- `.github/workflows/android_release.yml` — Android Release Build

### HereLiesAz/GraffitiXR — `android-build-and-github-release`
- `.github/workflows/android-ci.yml` — Android CI
- `.github/workflows/release-apk.yml` — Compile and Release APK

### HereLiesAz/Graffux — `release-other`
- `.github/workflows/android-github-release.yml` — Graffux Android GitHub Release
- `.github/workflows/android-play-release.yml` — Graffux Android Play Release

### HereLiesAz/IDEaz — `release-other`
- `.github/workflows/android-github-release.yml` — IDEaz Android GitHub Release
- `.github/workflows/android-play-release.yml` — IDEaz Android Play Release

### HereLiesAz/LogKitty — `android-build-and-github-release`
- `.github/workflows/android-ci.yml` — Android CI
- `.github/workflows/android-release-apk.yml` — Compile and Release APK
- `.github/workflows/build-and-release.yml` — Merged Build & Release

### HereLiesAz/LogKitty — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/MadeMeDance — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/MeatPiety — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/Middleman — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/desktop-release.yml` — Desktop Release

### HereLiesAz/QaRd — `release-other`
- `.github/workflows/android-github-release.yml` — QaRd Android GitHub Release
- `.github/workflows/android-play-release.yml` — QaRd Android Play Release

### HereLiesAz/QuicLoc — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/ReUp — `release-other`
- `.github/workflows/android-github-release.yml` — ReUp Android GitHub Release
- `.github/workflows/android-play-release.yml` — ReUp Android Play Release

### HereLiesAz/SphereSLAM — `android-build`
- `.github/workflows/ci.yml` — CI
- `.github/workflows/testapp.yml` — Test app

### HereLiesAz/TheLexorcist — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/WaveFrom — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/aive — `ci-validation`
- `.github/workflows/bitcos-engine.yml` — BITCOS Engine
- `.github/workflows/connector-deploy.yml` — Deploy Aive Connector
- `.github/workflows/relay-deploy.yml` — Deploy Aive Relay

### HereLiesAz/aive — `needs-manual-review`
- `.github/workflows/orchestration-specialist-training.yml` — Orchestration Specialist Training
- `.github/workflows/security-review.yml` — Security Review
- `.github/workflows/termux-proot-watch.yml` — Termux proot watch

### HereLiesAz/azphalt-whisper — `azp-sign-release`
- `.github/workflows/release.yml` — release
- `.github/workflows/sign-azp.yml` — sign-azp

### HereLiesAz/clappiest — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/convey — `github-pages-deploy`
- `.github/workflows/jekyll-gh-pages.yml` — Deploy docs to GitHub Pages
- `.github/workflows/static.yml` — Deploy static content to Pages

### HereLiesAz/convey-web — `ci-validation`
- `.github/workflows/build.yml` — Build
- `.github/workflows/ci.yml` — CI

### HereLiesAz/illumera — `release-other`
- `.github/workflows/android-github-release.yml` — illumera Android GitHub Release
- `.github/workflows/android-play-release.yml` — illumera Android Play Release
- `.github/workflows/desktop-release.yml` — Desktop and TV Release

### HereLiesAz/lamplight — `release-other`
- `.github/workflows/android-github-release.yml` — Lamplight Android GitHub Release
- `.github/workflows/android-play-release.yml` — Lamplight Android Play Release

### HereLiesAz/morphont — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release
- `.github/workflows/desktop-release.yml` — Desktop Release

### HereLiesAz/morphont — `wasm-ci`
- `.github/workflows/ci.yml` — CI
- `.github/workflows/pages.yml` — Publish to GitHub Pages

### HereLiesAz/onwordly — `ci-validation`
- `.github/workflows/ci.yml` — CI
- `.github/workflows/experiment.yml` — Experiment 001

### HereLiesAz/otherwise — `needs-manual-review`
- `.github/workflows/publish-kotlin.yml` — Publish Kotlin
- `.github/workflows/publish-npm.yml` — Publish npm
- `.github/workflows/publish-pypi.yml` — Publish PyPI

### HereLiesAz/sir-match-a-lot — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release
- `.github/workflows/desktop-release.yml` — Desktop Release

### HereLiesAz/stencil-artist — `release-other`
- `.github/workflows/android-github-release.yml` — Android GitHub Release
- `.github/workflows/android-play-release.yml` — Android Play Release

### HereLiesAz/stencil-artist — `wasm-ci`
- `.github/workflows/ci.yml` — CI
- `.github/workflows/github-pages-deploy.yml` — GitHub Pages Deploy


## Manual review

- `HereLiesAz/aive:.github/workflows/orchestration-specialist-training.yml` — Orchestration Specialist Training
- `HereLiesAz/aive:.github/workflows/security-review.yml` — Security Review
- `HereLiesAz/aive:.github/workflows/termux-proot-watch.yml` — Termux proot watch
- `HereLiesAz/hereliesaz.github.io:.github/workflows/publish_admin_staging.yml` — Publish Admin Staging
- `HereLiesAz/azphalt:.github/workflows/security-review.yml` — Security Review
- `HereLiesAz/Graffux:.github/workflows/stroke-data-kaggle.yml` — Stroke data → Kaggle
- `HereLiesAz/CaptureTheFlag:.github/workflows/ci.yml` — CI
- `HereLiesAz/onwordly:.github/workflows/kaggle-experiment.yml` — Kaggle Experiment 001
- `HereLiesAz/ExtrusionExtraction:.github/workflows/desktop-package.yml` — Native Package Validation
- `HereLiesAz/infinite-prompts:.github/workflows/pages.yml` — Pages
- `HereLiesAz/otherwise:.github/workflows/publish-kotlin.yml` — Publish Kotlin
- `HereLiesAz/otherwise:.github/workflows/publish-npm.yml` — Publish npm
- `HereLiesAz/otherwise:.github/workflows/publish-pypi.yml` — Publish PyPI

## Errors

- HereLiesAz/conveyance-expressive:.github/workflows/ci.yml: missing source file registry/1345202069/ci-899ce9c2.source.yml
- HereLiesAz/conveyance-liquid:.github/workflows/ci.yml: missing source file registry/1345203382/ci-899ce9c2.source.yml
- HereLiesAz/conveyance-bacterium:.github/workflows/ci.yml: missing source file registry/1345203982/ci-899ce9c2.source.yml
