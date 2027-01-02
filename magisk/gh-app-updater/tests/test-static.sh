#!/usr/bin/env sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
for script in customize.sh service.sh action.sh updater.sh build-zip.sh; do
  sh -n "$ROOT/$script"
done
grep -q '^id=gh-app-updater$' "$ROOT/module.prop"
grep -q 'com.android.vending' "$ROOT/updater.sh"
grep -q 'DIGEST_MISMATCH' "$ROOT/updater.sh"
grep -q 'versionCode' "$ROOT/updater.sh"
grep -q 'ADMIN_APP_SKIPPED' "$ROOT/updater.sh"
grep -q 'password for the HereLiesAz.com admin area' "$ROOT/README.md"
grep -q 'INSTALL_FAILED_UPDATE_INCOMPATIBLE' "$ROOT/updater.sh"
grep -q 'pm uninstall -k "$pkg"' "$ROOT/updater.sh"
awk '
  /INSTALL_FAILED_UPDATE_INCOMPATIBLE/ { signature=1 }
  /pm uninstall -k "\$pkg"/ { if (!signature) exit 1; uninstall=1 }
  END { if (!signature || !uninstall) exit 1 }
' "$ROOT/updater.sh"
echo "Magisk module static checks passed"
