#!/usr/bin/env sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
for script in "$ROOT"/customize.sh "$ROOT"/service.sh "$ROOT"/action.sh "$ROOT"/updater.sh "$ROOT"/build-zip.sh; do
  sh -n "$script"
done
grep -q 'com.android.vending' "$ROOT/updater.sh"
grep -q 'INSTALL_FAILED_UPDATE_INCOMPATIBLE' "$ROOT/updater.sh"
grep -q 'pm uninstall -k' "$ROOT/updater.sh"
grep -q 'pm install-multiple -r' "$ROOT/updater.sh"
grep -q 'backup_dir=' "$ROOT/updater.sh"
echo "Magisk updater static checks passed"
