# GitHub Android App Updater (Magisk)

A root module that scans **public** repositories owned by `HereLiesAz` and installs missing Android apps or updates non-Play installations from the newest GitHub Release. Private repositories are never queried.

## Safety rules

- An installed package whose installer is `com.android.vending` is never touched.
- An installed package with unknown installer attribution is skipped.
- An update is attempted only when the release APK's versionCode is higher than the installed versionCode.
- GitHub's release asset SHA-256 digest must be present and must match the downloaded APK.
- APK package name and versionCode are read from the APK manifest using `aapt`.
- The HereLiesAz.com Admin app in `hereliesaz.github.io` (package `com.hereliesaz.admin`) is **update-only**. If it is not already installed, the repository is skipped. The module never installs it, including during manual scans.
- The admin repository's APK must declare exactly `com.hereliesaz.admin`. The admin package is also rejected if published by another repository.
- Android Package Manager gets the first attempt at every update. Only `INSTALL_FAILED_UPDATE_INCOMPATIBLE` triggers an uninstall/reinstall fallback, using `pm uninstall -k` to request retention of app data.
- No uninstall occurs for ordinary install errors, failed downloads, checksum mismatches, unknown installer attribution, non-newer versions, or Google Play installations.
- Unsupported split APK sets, AABs, and releases without a standalone APK are skipped.

## Requirements

- Magisk 26+ (service-mode module)
- Android with `pm` and `dumpsys`
- `curl`, `jq`, `aapt`, and `sha256sum` available in PATH

The module fails closed if a required utility is missing. Install a trusted Android-compatible `aapt` binary and expose it in PATH before enabling automatic installation.

## Build

From the repository root:

    magisk/gh-app-updater/build-zip.sh

## Install

1. Build the flashable ZIP with the command above.
2. Flash it in Magisk and reboot.
3. Edit `/data/adb/modules/gh-app-updater/config.sh` if needed.
4. Run a dry scan first by setting `DRY_RUN=1`.
5. Set `DRY_RUN=0` to permit installation.

Logs: `/data/adb/gh-app-updater/updater.log` and `service.log`.

## Manual scan

Run as root:

    /data/adb/modules/gh-app-updater/action.sh

Disable periodic scanning by creating `/data/adb/modules/gh-app-updater/disable`. Remove the file to resume after service restart/reboot.

## Release discovery

The module paginates public repositories and reads each repository's latest non-draft GitHub Release. It selects one standalone APK, preferring universal/release filenames. It does not inspect private repositories or require private-repository credentials. An optional public-read token can raise GitHub API rate limits; keep its permissions limited to public repository metadata and releases.

## Limitations

GitHub's API may not expose a SHA-256 digest for older release assets. Those assets are skipped rather than installed without a trusted digest. Releases that publish split APKs or only AABs are also skipped.
