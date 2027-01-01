#!/system/bin/sh
# Public-release scanner. Fails closed on unknown package metadata, missing digest,
# Google Play installer attribution, downgrade attempts, and unsupported split APKs.
MODDIR=${0%/*}
CONFIG="$MODDIR/config.sh"
[ -r "$CONFIG" ] && . "$CONFIG"
OWNER="${GITHUB_OWNER:-HereLiesAz}"
DRY_RUN="${DRY_RUN:-0}"
INTERACTIVE=0
[ "${1:-}" = "--interactive" ] && INTERACTIVE=1
ADMIN_REPO="hereliesaz.github.io"
ADMIN_PACKAGE="com.hereliesaz.admin"
ADMIN_CHOICE="$STATE_DIR/install-admin-app"
STATE_DIR=/data/adb/gh-app-updater
CACHE="$STATE_DIR/cache"
LOG="$STATE_DIR/updater.log"
LOCK="$STATE_DIR/scan.lockdir"
mkdir -p "$CACHE" "$STATE_DIR"
if ! mkdir "$LOCK" 2>/dev/null; then echo "Another scan is running"; exit 0; fi
trap 'rmdir "$LOCK" 2>/dev/null || true' EXIT INT TERM
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }
need() { command -v "$1" >/dev/null 2>&1 || { log "ERROR: required command missing: $1"; exit 1; }; }
for c in curl jq aapt sha256sum pm dumpsys awk sed grep; do need "$c"; done
API=https://api.github.com
api() {
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    curl -fsSL --retry 2 -H "Authorization: Bearer $GITHUB_TOKEN" -H "Accept: application/vnd.github+json" "$1"
  else
    curl -fsSL --retry 2 -H "Accept: application/vnd.github+json" "$1"
  fi
}
excluded() {
  case ",${EXCLUDED_REPOSITORIES:-}," in *,"$1",*) return 0 ;; *) return 1 ;; esac
}
installed_installer() {
  pm list packages -i 2>/dev/null | awk -v p="$1" '
    index($0,"package:" p " ")==1 { for(i=1;i<=NF;i++) if($i ~ /^installer=/){sub(/^installer=/,"",$i); print $i; exit} }'
}
installed_version() {
  dumpsys package "$1" 2>/dev/null | awk '
    /versionCode=/ { for(i=1;i<=NF;i++) if($i ~ /^versionCode=/){sub(/^versionCode=/,"",$i); sub(/[^0-9].*/,"",$i); print $i; exit} }'
}
installed_base_apk() {
  pm path "$1" 2>/dev/null | sed -n 's/^package://p' | head -n1
}
signer_sha256() {
  command -v apksigner >/dev/null 2>&1 || return 1
  apksigner verify --print-certs "$1" 2>/dev/null |
    sed -n 's/.*certificate SHA-256 digest: *//p' | head -n1 | tr 'A-F' 'a-f'
}
asset_digest() {
  printf '%s' "$1" | sed -n 's/^sha256://p'
}
choose_apk() {
  # Prefer a universal/release APK; never attempt split/config APKs as standalone packages.
  jq -r '[.assets[] | select(.name|test("\\.apk$";"i")) | select(.name|test("(^|[-_.])(config|split)[-_.]";"i")|not)] |
    sort_by([(.name|test("universal";"i")|not),(.name|test("release";"i")|not),.name]) | .[0] // empty'
}
log "Starting public repository scan for $OWNER"
page=1
repo_count=0
asset_count=0
while :; do
  repos=$(api "$API/users/$OWNER/repos?type=public&per_page=100&page=$page&sort=updated") || { log "ERROR: repository listing failed"; exit 1; }
  count=$(printf '%s' "$repos" | jq 'length')
  [ "$count" -eq 0 ] && break
  printf '%s' "$repos" | jq -r '.[].name' | while IFS= read -r repo; do
    [ -z "$repo" ] && continue
    excluded "$repo" && { log "EXCLUDED $repo"; continue; }
    if [ "$repo" = "$ADMIN_REPO" ]; then
      choice=""
      [ -r "$ADMIN_CHOICE" ] && choice=$(cat "$ADMIN_CHOICE")
      if [ -z "$choice" ] && [ "$INTERACTIVE" = "1" ] && [ -t 0 ]; then
        echo
        echo "Optional app: HereLiesAz.com Admin"
        echo "This app is only useful to someone who has the password for the HereLiesAz.com admin area."
        printf "Install/update HereLiesAz.com Admin? [y/N] "
        IFS= read -r answer
        case "$answer" in
          y|Y|yes|YES) choice=1 ;;
          *) choice=0 ;;
        esac
        printf '%s\\n' "$choice" > "$ADMIN_CHOICE"
      fi
      [ "$choice" = "1" ] || { log "ADMIN_APP_SKIPPED: opt-in not enabled"; continue; }
    fi
    repo_count=$((repo_count+1))
    release=$(api "$API/repos/$OWNER/$repo/releases/latest" 2>/dev/null) || { log "NO_LATEST_RELEASE $repo"; continue; }
    [ "$(printf '%s' "$release" | jq -r '.draft // false')" = "true" ] && continue
    asset=$(printf '%s' "$release" | choose_apk)
    [ -z "$asset" ] && continue
    name=$(printf '%s' "$asset" | jq -r '.name')
    url=$(printf '%s' "$asset" | jq -r '.browser_download_url')
    digest=$(asset_digest "$(printf '%s' "$asset" | jq -r '.digest // empty')")
    [ -n "$digest" ] || { log "SKIP $OWNER/$repo $name: GitHub release has no SHA-256 digest"; continue; }
    file="$CACHE/$repo-$name"
    curl -fsSL --retry 2 "$url" -o "$file" || { log "DOWNLOAD_FAILED $OWNER/$repo $name"; rm -f "$file"; continue; }
    actual=$(sha256sum "$file" | awk '{print $1}')
    [ "$actual" = "$digest" ] || { log "DIGEST_MISMATCH $OWNER/$repo $name"; rm -f "$file"; continue; }
    badging=$(aapt dump badging "$file" 2>/dev/null) || { log "SKIP $OWNER/$repo $name: unreadable APK manifest"; rm -f "$file"; continue; }
    pkg=$(printf '%s\n' "$badging" | sed -n "s/^package: name='\\([^']*\\)'.*/\\1/p" | head -n1)
    code=$(printf '%s\n' "$badging" | sed -n "s/^package:.*versionCode='\\([0-9]*\\)'.*/\\1/p" | head -n1)
    [ -n "$pkg" ] && [ -n "$code" ] || { log "SKIP $OWNER/$repo $name: package/version metadata missing"; rm -f "$file"; continue; }
    # Reject APKs whose native libraries cannot run on this device.
    native_line=$(printf '%s\n' "$badging" | sed -n "s/^native-code: //p")
    if [ -n "$native_line" ]; then
      device_abis=$(getprop ro.product.cpu.abilist 2>/dev/null | tr ',' ' ')
      compatible=0
      for abi in $device_abis; do
        case " $native_line " in *"'$abi'"*) compatible=1 ;; esac
      done
      [ "$compatible" -eq 1 ] || { log "SKIP $OWNER/$repo $name: APK native ABI is incompatible with this device"; rm -f "$file"; continue; }
    fi
    installer=$(installed_installer "$pkg")
    if pm list packages 2>/dev/null | grep -Fqx "package:$pkg"; then
      case "$installer" in
        com.android.vending) log "PLAY_PROTECTED $pkg ($repo): left untouched"; rm -f "$file"; continue ;;
        "") log "SKIP $pkg ($repo): cannot determine installer source"; rm -f "$file"; continue ;;
      esac
      current=$(installed_version "$pkg")
      case "$current" in ''|*[!0-9]*) log "SKIP $pkg ($repo): cannot determine installed version"; rm -f "$file"; continue ;; esac
      [ "$code" -le "$current" ] && { log "CURRENT $pkg installed=$current release=$code"; rm -f "$file"; continue; }
      log "UPDATE $pkg $current -> $code from $OWNER/$repo"
      [ "$DRY_RUN" = "1" ] && { rm -f "$file"; continue; }
      result=$(pm install -r "$file" 2>&1)
      case "$result" in
        *INSTALL_FAILED_UPDATE_INCOMPATIBLE*)
          # Android requires a clean reinstall for an incompatible installed package.
          # This path is reachable only for known non-Play installs (Play was skipped above).
          # -k retains the app's data directory across uninstall/reinstall.
          log "REINSTALL_REQUIRED $pkg: Android rejected in-place update; preserving app data"
          uninstall_result=$(pm uninstall -k "$pkg" 2>&1)
          case "$uninstall_result" in
            *Success*)
              log "UNINSTALLED_FOR_REINSTALL $pkg"
              result=$(pm install "$file" 2>&1)
              ;;
            *)
              log "UNINSTALL_FAILED $pkg: $uninstall_result"
              result="$uninstall_result"
              ;;
          esac
          ;;
      esac
          else
            log "UNINSTALL_BLOCKED $pkg: signer differs or cannot be verified; existing app preserved"
          fi
          ;;
      esac
          ;;
      esac
    else
      log "INSTALL $pkg version=$code from $OWNER/$repo"
      [ "$DRY_RUN" = "1" ] && { rm -f "$file"; continue; }
      result=$(pm install "$file" 2>&1)
    fi
    case "$result" in *Success*) log "INSTALLED $pkg version=$code" ;; *) log "INSTALL_FAILED $pkg: $result" ;; esac
    rm -f "$file"
  done
  [ "$count" -lt 100 ] && break
  page=$((page+1))
done
log "Public repository scan complete"
