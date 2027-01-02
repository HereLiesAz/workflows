#!/usr/bin/env sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
for script in customize.sh service.sh action.sh updater.sh build-zip.sh; do
  sh -n "$ROOT/$script"
done
grep -q '^id=gh-app-updater$' "$ROOT/module.prop"
grep -q 'com.android.vending' "$ROOT/updater.sh"
grep -q 'DIGEST_MISMATCH' "$ROOT/updater.sh"
grep -q 'INSTALL_FAILED_UPDATE_INCOMPATIBLE' "$ROOT/updater.sh"
grep -q 'versionCode' "$ROOT/updater.sh"
grep -q 'ADMIN_APP_NOT_INSTALLED' "$ROOT/updater.sh"
grep -q 'ADMIN_APP_PACKAGE_MISMATCH' "$ROOT/updater.sh"
grep -q 'ADMIN_APP_WRONG_REPOSITORY' "$ROOT/updater.sh"
grep -q 'com.hereliesaz.admin' "$ROOT/updater.sh"
grep -q 'pm uninstall -k "$pkg"' "$ROOT/updater.sh"
grep -q 'pm path "$pkg"' "$ROOT/updater.sh"
grep -Fq 'pm install-multiple "$backup_dir"/*.apk' "$ROOT/updater.sh"
grep -q 'ROLLBACK_RESTORED' "$ROOT/updater.sh"
grep -q 'ROLLBACK_FAILED' "$ROOT/updater.sh"
! grep -q 'install-admin-app\|ADMIN_CHOICE\|INTERACTIVE' "$ROOT/updater.sh"
echo "Magisk module static checks passed"
