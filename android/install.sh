#!/bin/sh
# The Orbit app for Android: build it on this Mac, then install it on the tablet or phone.
#
#   android/install.sh                 build dist/Orbit.apk; the device downloads it: Settings → Machines → Android app…
#   android/install.sh --adb           also install it over adb (USB debugging, or Wireless debugging: adb pair, adb connect)
#   android/install.sh --adb --link URL   … and pair it with that link (Settings → Machines → Tablet… / Phone…'s)
#
# What it needs and installs if missing (Homebrew, no sudo): JDK 17, Android's command-line tools, then the SDK pieces
# (platform 35, build tools, platform tools) into ~/Library/Android/sdk (ANDROID_HOME to choose). Signed with this
# Mac's debug key (~/.android/debug.keystore, made on the first build): every build installs over the last, no expiry.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(dirname "$HERE")
ADB_INSTALL=0
LINK=""
while [ $# -gt 0 ]; do
  case "$1" in
    --adb) ADB_INSTALL=1 ;;
    --link) LINK=${2:-}; shift ;;
    *) echo "android/install.sh: unknown option $1 (--adb, --link URL)" >&2; exit 2 ;;
  esac
  shift
done
say() { printf '\033[1morbit android:\033[0m %s\n' "$*"; }

command -v brew >/dev/null 2>&1 || { echo "Homebrew is needed (https://brew.sh)" >&2; exit 1; }
JDK=$(brew --prefix)/opt/openjdk@17
[ -d "$JDK" ] || { say "installing JDK 17"; brew install openjdk@17; }
export JAVA_HOME="$JDK/libexec/openjdk.jdk/Contents/Home"
export ANDROID_HOME=${ANDROID_HOME:-$HOME/Library/Android/sdk}
SM="$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager"
if [ ! -x "$SM" ]; then
  BREW_SM="$(brew --prefix)/share/android-commandlinetools/cmdline-tools/latest/bin/sdkmanager"
  [ -x "$BREW_SM" ] || { say "installing Android's command-line tools"; brew install --cask android-commandlinetools; }
  mkdir -p "$ANDROID_HOME"
  yes | "$BREW_SM" --sdk_root="$ANDROID_HOME" --licenses >/dev/null 2>&1 || true
  "$BREW_SM" --sdk_root="$ANDROID_HOME" "cmdline-tools;latest" >/dev/null
fi
if [ ! -d "$ANDROID_HOME/platforms/android-35" ] || [ ! -d "$ANDROID_HOME/build-tools/35.0.0" ] || [ ! -x "$ANDROID_HOME/platform-tools/adb" ]; then
  say "installing the Android SDK (platform 35, build tools, platform tools)"
  yes | "$SM" --licenses >/dev/null 2>&1 || true
  "$SM" "platform-tools" "platforms;android-35" "build-tools;35.0.0" >/dev/null
fi
echo "sdk.dir=$ANDROID_HOME" > "$HERE/local.properties"

say "building"
t0=$(date +%s)
(cd "$HERE" && ./gradlew assembleDebug -q)
mkdir -p "$ROOT/dist"
cp "$HERE/app/build/outputs/apk/debug/app-debug.apk" "$ROOT/dist/Orbit.apk"
# its version, for the apps to update themselves to (GET /android/version), and the word to them (the pages pass it on)
"$ANDROID_HOME/build-tools/35.0.0/aapt2" dump badging "$ROOT/dist/Orbit.apk" | sed -n "s/^package: .*versionCode='\([0-9]*\)'.*versionName='\([^']*\)'.*/{\"versionCode\": \1, \"versionName\": \"\2\"}/p" > "$ROOT/dist/Orbit.json"
curl -fsS -X POST "http://127.0.0.1:${ORBIT_PORT:-8770}/api/android/built" >/dev/null 2>&1 && TOLD=1 || TOLD=0
say "built dist/Orbit.apk ($(du -h "$ROOT/dist/Orbit.apk" | cut -f1 | tr -d ' '), $(( $(date +%s) - t0 ))s, $(cat "$ROOT/dist/Orbit.json"))"
[ "$TOLD" = 1 ] && say "the apps installed update themselves now (after a call, if one is on)" || say "the server is not running: the apps update when they next come to the front"
say "a first install: on the device, Settings → Machines → Android app…"

[ "$ADB_INSTALL" = 1 ] || exit 0
ADB="$ANDROID_HOME/platform-tools/adb"
[ -n "$("$ADB" devices | sed 1d | grep -w device)" ] || { echo "no device over adb: USB debugging on, or Wireless debugging (adb pair IP:PORT, adb connect IP:PORT)" >&2; exit 1; }
"$ADB" install -r -g "$ROOT/dist/Orbit.apk"
if [ -n "$LINK" ]; then
  "$ADB" shell am start -n dev.orbit.app/.MainActivity -a dev.orbit.app.LINK --es link "'$LINK'" >/dev/null
  say "installed and paired"
else
  "$ADB" shell am start -n dev.orbit.app/.MainActivity >/dev/null
  say "installed (first start: scan Settings → Machines → Tablet… or Phone…)"
fi
