#!/usr/bin/env sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
OUT="${1:-$HERE/gh-app-updater.zip}"
case "$OUT" in /*) ;; *) OUT="$(pwd)/$OUT" ;; esac
mkdir -p "$(dirname "$OUT")"
command -v zip >/dev/null 2>&1 || { echo "zip is required to build the Magisk package" >&2; exit 1; }
rm -f "$OUT"
(cd "$HERE" && zip -9 -q "$OUT" module.prop customize.sh service.sh action.sh updater.sh config.sh README.md)
echo "Created $OUT"
