#!/system/bin/sh
MODDIR=${0%/*}
CONFIG="$MODDIR/config.sh"
[ -r "$CONFIG" ] && . "$CONFIG"
INTERVAL="${SCAN_INTERVAL_SECONDS:-21600}"
case "$INTERVAL" in ''|*[!0-9]*) INTERVAL=21600 ;; esac
[ "$INTERVAL" -lt 1800 ] && INTERVAL=1800
mkdir -p /data/adb/gh-app-updater
sleep 90
while [ ! -f "$MODDIR/disable" ]; do
  "$MODDIR/updater.sh" --once >> /data/adb/gh-app-updater/service.log 2>&1
  sleep "$INTERVAL"
done
