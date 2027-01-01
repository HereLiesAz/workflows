# GitHub Android App Updater (Magisk)

A root module that scans **public** repositories owned by `HereLiesAz` and installs missing Android apps or updates non-Play installations from the newest GitHub Release. Private repositories are never queried.

## Safety rules

- An installed package whose installer is `com.android.vending` is never touched.
- An installed package with unknown installer attribution is skipped.
- An update is attempted only when the release APK's versionCode is higher than the installed versionCode.
- GitHub's release asset SHA-256 digest must be present and must match the downloaded APK.
- Android Package Manager enforces signing-certificate continuity for in-place updates. If it returns `INSTALL_FAILED_UPDATE_INCOMPATIBLE`, the module uninstalls and reinstalls that non-Play app because Android rejected the in-place replacement.
- The fallback uses `pm uninstall -k` to retain the app data directory. Other installation errors never trigger an uninstall.
- Google Play installs are excluded before either the update or uninstall path.
- APK package name and versionCode are read from the APK manifest using `aapt`.
- Unsupported split APK sets, AABs, and releases without a standalone APK are skipped. The module never guesses how to assemble split packages.

## Requirements

- Magisk 26+ (service-mode module)
- Android with `pm`, `dumpsys`, and `flock`
- `curl`, `jq`, `aapt`, and `sha256sum` available in PATH

The module deliberately fails closed if a required utility is missing. Install a trusted Android-compatible `aapt` binary and expose it in PATH before enabling automatic installation. Do not substitute an untrusted binary.

## Build the flashable ZIP

From the repository root:

```sh
magisk/gh-app-updater/build-zip.sh
```

The script creates `magisk/gh-app-updater/gh-app-updater.zip` with `module.prop` at the archive root, ready for Magisk to flash.

## Install

1. Clone this repository and run `magisk/gh-app-updater/build-zip.sh` to create the flashable ZIP, or download a published module ZIP when available.
2. Flash it in Magisk and reboot.
3. Edit `/data/adb/modules/gh-app-updater/config.sh` if needed.
4. Run a dry scan first by setting `DRY_RUN=1`, then invoke the module action from Magisk.
5. Set `DRY_RUN=0` to permit installation.

Logs: `/data/adb/gh-app-updater/updater.log` and `service.log`.

## Optional HereLiesAz.com Admin app

The `hereliesaz.github.io` repository publishes the HereLiesAz.com Admin Android app (package `com.hereliesaz.admin`). It is **opt-in** and is not installed by unattended background scans until you explicitly enable it. Run the manual action from an interactive root shell to receive this prompt:

> Install/update HereLiesAz.com Admin? This app is only useful to someone who has the password for the HereLiesAz.com admin area.

Your answer is saved in `/data/adb/gh-app-updater/install-admin-app`. Answering no keeps it excluded. To change your choice later, remove that file and run the manual action again. If you answer yes, the normal Play Store protection, checksum, package/version, ABI, and signature safeguards still apply.

## Manual scan

Run as root from an interactive terminal to receive the optional admin-app prompt:

```sh
/data/adb/modules/gh-app-updater/action.sh
```

Disable periodic scanning by creating `/data/adb/modules/gh-app-updater/disable`. Remove the file to resume after service restart/reboot.

## Release discovery

The module paginates public repositories and reads each repository's latest non-draft GitHub Release. It selects one standalone APK, preferring universal/release filenames. It does not inspect private repositories or require private-repository credentials. An optional public-read token can raise GitHub API rate limits; keep its permissions limited to public repository metadata and releases.

## Important limitation

GitHub's API may not expose a SHA-256 digest for older release assets. Those assets are skipped rather than installed without a trusted digest. Releases that publish split APKs or only AABs are also skipped. A later revision can add verified split-set installation and build a supported Android `aapt` dependency into the module.
