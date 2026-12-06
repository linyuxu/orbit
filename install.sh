#!/bin/sh
# Orbit on a Mac in one step: the tools it needs, Orbit itself, the Mac app.
#
#   curl -fsSL https://raw.githubusercontent.com/linyuxu/orbit/main/install.sh | sh
#
# It installs what is missing (Xcode's command-line tools for git and the compiler, uv, Rust), clones Orbit into
# ~/orbit (ORBIT_DIR=… to choose; an existing clone is updated), runs uv sync, builds and installs
# ~/Applications/Orbit.app, makes `orbit` and `orbit-agent` available in every terminal, and opens the app.
# Run it again to update. --no-install: build only (no app in ~/Applications, no tools, nothing opened).
set -eu
REPO=https://github.com/linyuxu/orbit.git
DIR=${ORBIT_DIR:-$HOME/orbit}
INSTALL=1
[ "${1:-}" = "--no-install" ] && INSTALL=0
say() { printf '\033[1morbit:\033[0m %s\n' "$*"; }
die() { printf '\033[1morbit:\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = Darwin ] || die "this installs the Mac app; on Linux follow the README's Quick start (git clone, uv sync, cli/orbit serve)"
[ "$(uname -m)" = arm64 ] || say "note: Orbit is built and tested on Apple silicon"

# 1. Xcode's command-line tools: git, and the compiler and linker Rust needs
if ! xcode-select -p >/dev/null 2>&1; then
  xcode-select --install >/dev/null 2>&1 || true
  die "macOS is installing Xcode's command-line tools (a window opened): when it is done, run this again"
fi

# 2. uv (it fetches Python 3.12; Orbit uses the standard library only)
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  say "installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

# 3. Rust (for the app's native window)
if ! command -v cargo >/dev/null 2>&1; then
  say "installing Rust"
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal
  . "$HOME/.cargo/env"
fi

# 4. Orbit: a clone, or the existing one updated
if [ -d "$DIR/.git" ]; then
  say "updating $DIR"
  git -C "$DIR" pull --ff-only
else
  [ -e "$DIR" ] && die "$DIR exists and is not a clone of Orbit: ORBIT_DIR=… to put it elsewhere"
  say "cloning Orbit into $DIR"
  git clone "$REPO" "$DIR"
fi
cd "$DIR"
uv sync

# 5. the Mac app (~/Applications/Orbit.app; it runs the server from this clone)
say "building the Mac app (the first build takes a few minutes)"
if [ "$INSTALL" = 1 ]; then app/build-app.sh; else app/build-app.sh --no-install; fi

[ "$INSTALL" = 1 ] || { say "built: $DIR/dist/Orbit.app (not installed)"; exit 0; }

# 6. orbit and orbit-agent in every terminal, and the skill that teaches the agents to use them
cli/orbit tools install

agents=""
for a in claude codex agy opencode; do command -v "$a" >/dev/null 2>&1 && agents="$agents $a"; done
[ -n "$agents" ] || say "no agent found: install and sign in to Claude Code (claude), Codex (codex), agy or OpenCode (opencode)"

say "done: Orbit is in ~/Applications (agents:${agents:- none yet})"
open "$HOME/Applications/Orbit.app"
