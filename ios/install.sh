#!/bin/bash
# Build the Orbit app for iOS, sign it with your Xcode team and install it on your iPhone (or iPad).
#
#   ./install.sh            build, sign, install (USB, or Wi-Fi once paired)
#   ./install.sh --refresh  the same, only when the last install is 5 days old or more (a free Apple ID signs for 7 days)
#   ./install.sh --daily    run --refresh every day from now on (a launchd agent; --daily off removes it)
#
# Once: Xcode → Settings → Accounts: add your Apple ID (free is enough). Connect the iPhone by cable, trust this Mac,
# turn on Settings → Privacy & Security → Developer Mode, and the first time open Settings → General → VPN & Device
# Management → trust your Apple ID. After that the iPhone installs over Wi-Fi (same network, unlocked or charging).
set -euo pipefail
cd "$(dirname "$0")"
STATE="$HOME/.orbit/ios-install.json"
LABEL="dev.orbit.ios-refresh"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
say() { echo "orbit ios: $*"; }

if [ "${1:-}" = "--daily" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  if [ "${2:-}" = "off" ]; then rm -f "$PLIST"; say "daily refresh off"; exit 0; fi
  mkdir -p "$(dirname "$PLIST")" "$HOME/.orbit"
  cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PWD/install.sh</string><string>--refresh</string></array>
  <key>StartInterval</key><integer>10800</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$HOME/.orbit/ios-install.log</string>
  <key>StandardErrorPath</key><string>$HOME/.orbit/ios-install.log</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin</string></dict>
</dict></plist>
PL
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  say "refresh on (every 3 h and at login, when the install is 5 days old; log: ~/.orbit/ios-install.log)"
  exit 0
fi

last=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('at', 0))" "$STATE" 2>/dev/null || echo 0)
age=$(( $(date +%s) - ${last%.*} ))
if [ "${1:-}" = "--refresh" ] && [ "$age" -lt $((5 * 86400)) ]; then
  say "installed $((age / 3600)) h ago: nothing to do"; exit 0
fi
date "+%F %T"
MODE="${1:-}"
trap 'rc=$?; if [ $rc -ne 0 ] && [ "$MODE" = "--refresh" ] && [ "$age" -ge $((6 * 86400)) ]; then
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
[ -n "$DEV" ] || { say "no iPhone in reach (cable, or the same Wi-Fi once paired)"; exit 2; }

locked() {  # (passcodeRequired: locked now)
  local j; j=$(mktemp)
  xcrun devicectl device info lockState --device "$DEV" --json-output "$j" >/dev/null 2>&1 || { rm -f "$j"; return 1; }
  python3 -c "import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))['result'].get('passcodeRequired') else 1)" "$j"; local rc=$?
  rm -f "$j"; return $rc
}

command -v xcodegen >/dev/null || brew install xcodegen
xcodegen generate --quiet
xcodebuild -project Orbit.xcodeproj -scheme Orbit -configuration Release -destination 'generic/platform=iOS' \
  -derivedDataPath build -allowProvisioningUpdates DEVELOPMENT_TEAM="$TEAM" build -quiet
APP=build/Build/Products/Release-iphoneos/Orbit.app
# A locked iPhone takes the install while its developer disk image is mounted (since its last restart, once unlocked);
# after a restart it needs the phone unlocked: then ask on the phone, and wait for it (20 min at most).
if ! xcrun devicectl device install app --device "$DEV" "$APP" > "$HOME/.orbit/ios-install.last" 2>&1; then
  grep -qi "locked" "$HOME/.orbit/ios-install.last" || { cat "$HOME/.orbit/ios-install.last"; exit 4; }
  if [ "$MODE" = "--refresh" ]; then
    orbit-agent notify --key "ios-unlock-$(date +%F)" "Orbit app: unlock the iPhone for a minute" \
      "The Mac re-signs the app now (it stops opening $(( 7 - age / 86400 )) day(s) from now otherwise)." >/dev/null 2>&1 || true
  fi
  say "the iPhone is locked (restarted since its last install): waiting for it to be unlocked (20 min at most)"
  for _ in $(seq 1 60); do sleep 20; locked || break; done
  locked && { say "still locked: next time"; exit 3; }
  xcrun devicectl device install app --device "$DEV" "$APP"
fi
mkdir -p "$(dirname "$STATE")"
printf '{"at": %s, "device": "%s"}\n' "$(date +%s)" "$DEV" > "$STATE"
say "installed on $DEV; signed until $(date -v+7d '+%F')"
