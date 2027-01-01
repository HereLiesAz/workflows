#!/system/bin/sh
MODDIR=${0%/*}
exec "$MODDIR/updater.sh" --interactive
