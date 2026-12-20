#!/bin/bash
# Build the Orbit app for iOS, sign it with your Xcode team and install it on your iPhone (or iPad).
#
#   ./install.sh             build, sign, install (USB, or Wi-Fi once paired; the phone may be locked)
#   ./install.sh --refresh   the same, only when the installed app's profile expires within 2 days (a free Apple ID's
#                            lasts 7); with no Apple ID in Xcode it can't be renewed: a notification says to sign in
#   ./install.sh --schedule  re-sign from Orbit's scheduler from now on: a watch every 3 h runs --watch (no agent; one
#                            wakes only when it fails, to look into it); --schedule off removes it
#   ./install.sh --watch     --refresh for that watch: prints nothing when all is well, one event line when it failed
#   ./install.sh --ota       build and pack it into dist/Orbit.ipa for an install from a link, the phone anywhere on
#                            the tailnet: Safari on it opens https://<this Mac>.ts.net:8443/ios/install?token=… (its
#                            profile names the phone; it is signed for 7 days from the build, as an install by cable).
#                            Signed by a free Apple ID, iOS refused it (2026-12-08: the icon greyed, then went back)
#
# Once: Xcode → Settings → Accounts: add your Apple ID (free is enough); open ios/Orbit.xcodeproj once, target Orbit →
# Signing & Capabilities → Team: your Personal Team. Connect the iPhone by cable, trust this Mac, turn on Settings →
# Privacy & Security → Developer Mode, and the first time open Settings → General → VPN & Device Management → trust
# your Apple ID. After that the iPhone installs over Wi-Fi (same network).
set -euo pipefail
SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
cd "$(dirname "$SELF")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"  # (run by the Orbit server: its PATH may be short)
STATE="$HOME/.orbit/ios-install.json"
LOG="$HOME/.orbit/ios-install.log"
NAME="Orbit iOS app: re-sign"
say() { echo "orbit ios: $*"; }

if [ "${1:-}" = "--schedule" ]; then
  launchctl bootout "gui/$(id -u)/dev.orbit.ios-refresh" 2>/dev/null || true  # (the launchd agent of before)
  rm -f "$HOME/Library/LaunchAgents/dev.orbit.ios-refresh.plist"
  old=$(orbit-agent schedule --json | python3 -c "import json,sys; print(' '.join(x['id'] for x in json.load(sys.stdin) if x['name'] == sys.argv[1]))" "$NAME")
  for id in $old; do orbit-agent schedule rm "$id" >/dev/null; done
  if [ "${2:-}" = "off" ]; then say "re-sign schedule off"; exit 0; fi
  orbit-agent schedule watch --every 3h --timeout 30m --name "$NAME" --folder "$(cd .. && pwd)" --close --max 2 \
    --check "'$PWD/install.sh' --watch" \
    "The Orbit app for iOS could not be re-signed (ios/install.sh --watch; a free Apple ID signs for 7 days). Read ~/.orbit/ios-install.log, find why, fix what can be fixed here and run ios/install.sh; if the phone or the Apple account needs the user (unlock, trust, sign in), notify them with what to do."
  exit 0
fi

WATCH=""
if [ "${1:-}" = "--watch" ]; then  # (the scheduler's check: its output is events; the run's log goes to the file)
  WATCH=1
  set +e
  "$SELF" --refresh >> "$LOG" 2>&1; rc=$?
  set -e
  if [ $rc -ne 0 ]; then
    printf '{"id": "ios-resign-%s", "text": "ios/install.sh --refresh exited %s: %s"}\n' "$(date +%F)" "$rc" \
      "$( (grep -E "ERROR|error:|orbit ios:" "$LOG" | tail -2) | tr '\n"\\' '   ' | cut -c1-300)"
  fi
  exit 0
fi

# When the app on the phone stops opening: its profile's ExpirationDate (kept at the install). Not the install's time + 7
# days: with no Apple ID in Xcode, a build signs with the cached profile, whose 7 days ran from when it was made.
expires() { security cms -D -i "$1" 2>/dev/null | plutil -extract ExpirationDate raw - 2>/dev/null \
  | python3 -c "import sys,datetime; print(int(datetime.datetime.fromisoformat(sys.stdin.read().strip().replace('Z','+00:00')).timestamp()))" 2>/dev/null || echo 0; }
last=$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(d.get('expires') or d.get('at', 0) + 7 * 86400)" "$STATE" 2>/dev/null || echo 0)
left=$(( ${last%.*} - $(date +%s) ))
if [ "${1:-}" = "--refresh" ] && [ "$left" -gt $((2 * 86400)) ]; then
  say "signed for $((left / 3600)) h more: nothing to do"; exit 0
fi
date "+%F %T"
MODE="${1:-}"
trap 'rc=$?; if [ $rc -ne 0 ] && [ "$MODE" = "--refresh" ] && [ "$left" -le $((86400)) ]; then
  orbit-agent notify --key "ios-resign-$(date +%F)" "Orbit app: not re-signed" \
    "It stops opening within a day. Have the iPhone unlocked on the Mac'"'"'s Wi-Fi, or run ios/install.sh." || true; fi' EXIT

TEAM="${ORBIT_IOS_TEAM:-$(cat "$HOME/.orbit/ios-team" 2>/dev/null || true)}"
if [ -z "$TEAM" ] && [ -f Orbit.xcodeproj/project.pbxproj ]; then  # (picked once in Xcode: Signing & Capabilities → Team)
  TEAM=$(sed -n 's/.*DEVELOPMENT_TEAM = \([A-Z0-9]\{10\}\);.*/\1/p' Orbit.xcodeproj/project.pbxproj | head -1 || true)
fi
if [ -z "$TEAM" ]; then  # the team of this Mac's Apple Development certificate (Xcode makes it with the account)
  TEAM=$(security find-certificate -a -c "Apple Development" -p 2>/dev/null | openssl x509 -noout -subject 2>/dev/null \
         | sed -n 's/.*OU *= *\([A-Z0-9]\{10\}\).*/\1/p' | head -1 || true)
fi
if [ -z "$TEAM" ]; then
  TEAM=$(defaults read com.apple.dt.Xcode IDEProvisioningTeamByIdentifier 2>/dev/null | sed -n 's/.*teamID = \([A-Z0-9]\{10\}\);.*/\1/p' | head -1 || true)
fi
[ -n "$TEAM" ] || { say "no Apple team: Xcode → Settings → Accounts, add your Apple ID; then open ios/Orbit.xcodeproj, target Orbit → Signing & Capabilities → Team: your Personal Team (or ORBIT_IOS_TEAM=…)"; exit 1; }
mkdir -p "$HOME/.orbit" && echo "$TEAM" > "$HOME/.orbit/ios-team"

J=$(mktemp)
xcrun devicectl list devices --json-output "$J" >/dev/null 2>&1 || true
DEV="${ORBIT_IOS_DEVICE:-$(python3 - "$J" <<'PY'
import json, sys
try:
    ds = json.load(open(sys.argv[1]))["result"]["devices"]
except Exception:
    ds = []
ok = [d for d in ds if d.get("hardwareProperties", {}).get("platform") == "iOS"
      and d.get("connectionProperties", {}).get("tunnelState") != "unavailable"]
print(ok[0]["identifier"] if ok else "")
PY
)}"
rm -f "$J"
[ -n "$DEV" ] || [ "$MODE" = "--ota" ] || { say "no iPhone in reach (cable, or the same Wi-Fi once paired; or --ota: from a link)"; exit 2; }

locked() {  # (passcodeRequired: locked now)
  local j; j=$(mktemp)
  xcrun devicectl device info lockState --device "$DEV" --json-output "$j" >/dev/null 2>&1 || { rm -f "$j"; return 1; }
  python3 -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))['result'].get('passcodeRequired') else 1)" "$j"; local rc=$?
  rm -f "$j"; return $rc
}

command -v xcodegen >/dev/null || brew install xcodegen
xcodegen generate --quiet
signin() {  # (Xcode has no Apple ID: only the user can sign in; say so now, not when the app stops opening)
  orbit-agent notify --key "ios-signin-$(date +%F)" "Orbit app: sign in to Xcode" \
    "Xcode → Settings → Accounts: add your Apple ID, or the app stops opening in $(( left / 3600 )) h. $1" >/dev/null 2>&1 || true
  say "Xcode has no Apple ID: Xcode → Settings → Accounts, add it; then run ios/install.sh. $1"; exit 5
}
B=$(mktemp)
set +e
xcodebuild -project Orbit.xcodeproj -scheme Orbit -configuration Release -destination 'generic/platform=iOS' \
  -derivedDataPath build -allowProvisioningUpdates DEVELOPMENT_TEAM="$TEAM" CURRENT_PROJECT_VERSION="$(date +%y%m%d%H%M)" build -quiet \
  2>&1 | tee "$B"; rc=${PIPESTATUS[0]}
set -e
if [ "$rc" -ne 0 ]; then grep -q "No Accounts" "$B" && { rm -f "$B"; signin "(The build failed.)"; }; rm -f "$B"; exit "$rc"; fi
rm -f "$B"
APP=build/Build/Products/Release-iphoneos/Orbit.app
EXP=$(expires "$APP/embedded.mobileprovision")
if [ "$MODE" != "--ota" ] && [ "$EXP" -gt 0 ] && [ $(( EXP - $(date +%s) )) -lt $((5 * 86400)) ]; then
  signin "(Xcode reused a cached profile that expires $(date -r "$EXP" '+%F %H:%M').)"
fi
if [ "$MODE" = "--ota" ]; then  # (Payload/Orbit.app zipped, and what the manifest says: the server's /ios/manifest.plist)
  P=$(mktemp -d); mkdir "$P/Payload"; cp -R "$APP" "$P/Payload/"
  mkdir -p ../dist; rm -f ../dist/Orbit.ipa; (cd "$P" && zip -qry "$OLDPWD/../dist/Orbit.ipa" Payload); rm -rf "$P"
  printf '{"id": "%s", "version": "%s", "built": %s}\n' "$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$APP/Info.plist")" \
    "$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' "$APP/Info.plist")" "$(date +%s)" > ../dist/Orbit.ipa.json
  say "packed dist/Orbit.ipa ($(du -h ../dist/Orbit.ipa | cut -f1)); on the iPhone, Safari: <this Mac's Orbit URL>/ios/install?token=…"
  exit 0
fi
# A locked iPhone takes the install while its developer disk image is mounted (since its last restart, once unlocked);
# after a restart it needs the phone unlocked: then ask on the phone, and wait for it (20 min at most).
if ! xcrun devicectl device install app --device "$DEV" "$APP" > "$HOME/.orbit/ios-install.last" 2>&1; then
  grep -qi "locked" "$HOME/.orbit/ios-install.last" || { cat "$HOME/.orbit/ios-install.last"; exit 4; }
  if [ "$MODE" = "--refresh" ]; then
    orbit-agent notify --key "ios-unlock-$(date +%F)" "Orbit app: unlock the iPhone for a minute" \
      "The Mac re-signs the app now (it stops opening in $(( left / 3600 )) h otherwise)." >/dev/null 2>&1 || true
  fi
  say "the iPhone is locked (restarted since its last install): waiting for it to be unlocked (20 min at most)"
  for _ in $(seq 1 60); do sleep 20; locked || break; done
  locked && { say "still locked: next time"; exit 3; }
  xcrun devicectl device install app --device "$DEV" "$APP"
fi
mkdir -p "$(dirname "$STATE")"
printf '{"at": %s, "device": "%s", "expires": %s}\n' "$(date +%s)" "$DEV" "$EXP" > "$STATE"
say "installed on $DEV; signed until $(date -r "$EXP" '+%F %H:%M')"
