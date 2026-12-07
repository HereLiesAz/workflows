#!/usr/bin/env bash
# Resolve the R8/ProGuard mapping.txt for an App Bundle into $RUNNER_TEMP/mapping.txt.
# Order: explicit MAPPING_FILE, the bundle variant's build output, the copy AGP embeds in the
# bundle (exact for this AAB), then any build output. Fails when none exists: Play releases must
# ship a mapping.
set -euo pipefail
mapping="${MAPPING_FILE:-}"
if [ -n "$mapping" ] && [ ! -s "$mapping" ]; then
  echo "::error::Configured mapping_file does not exist or is empty: $mapping" >&2
  exit 1
fi
if [ -z "$mapping" ]; then
  module="${AAB_PATH%%/build/outputs/bundle/*}"
  relative="${AAB_PATH#*/build/outputs/bundle/}"
  variant="${relative%%/*}"
  candidate="$module/build/outputs/mapping/$variant/mapping.txt"
  if [ -s "$candidate" ]; then mapping="$candidate"; fi
fi
canonical="$RUNNER_TEMP/mapping.txt"
if [ -z "$mapping" ]; then
  # The copy AGP embeds in the bundle is exact for this AAB, so it outranks any mapping.txt found on
  # disk. No `grep -q` here: under pipefail its early exit SIGPIPEs unzip and reports "absent".
  embedded='BUNDLE-METADATA/com.android.tools.build.obfuscation/proguard.map'
  if [ -f "$AAB_PATH" ] && unzip -Z1 "$AAB_PATH" | grep -Fx -- "$embedded" > /dev/null; then
    unzip -p "$AAB_PATH" "$embedded" > "$canonical"
    if [ -s "$canonical" ]; then mapping="$canonical"; fi
  fi
fi
if [ -z "$mapping" ]; then
  mapping="$(find . -type f -path '*/build/outputs/mapping/*/mapping.txt' -size +0c | sort | head -1 || true)"
fi
test -n "$mapping" && test -s "$mapping" || {
  echo "::error::Play publishing requires a nonempty R8/ProGuard mapping.txt, but none was produced for $AAB_PATH" >&2
  exit 1
}
if [ "$mapping" != "$canonical" ]; then cp "$mapping" "$canonical"; fi
test -s "$canonical"
echo "MAPPING_FILE=$canonical" >> "$GITHUB_ENV"
echo "path=$canonical" >> "$GITHUB_OUTPUT"
