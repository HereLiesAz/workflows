#!/system/bin/sh
# Magisk installer hook. Keep scripts executable and all other module files readable.
set_perm_recursive "$MODPATH" 0 0 0755 0644
set_perm "$MODPATH/service.sh" 0 0 0755
set_perm "$MODPATH/action.sh" 0 0 0755
set_perm "$MODPATH/updater.sh" 0 0 0755
ui_print "- GitHub Android App Updater installed"
ui_print "- Public repositories only: HereLiesAz"
ui_print "- Install a trusted Android-compatible aapt binary in PATH before enabling scans"
