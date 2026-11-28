#!/usr/bin/env bash
# Install the Herdr Works panel + the worktree-session workflow skills.
#
# What it does (idempotent, every existing target is backed up first):
#   1. copies the three mods into   <HERDR_APP_HOME>/mods/{work-panel,tabs-work,files-md}
#   2. copies the layout clone into <HERDR_APP_HOME>/layouts/main-work.json
#   3. installs the skills from install/skills/ into ~/.agents/skills/{worktree-session,herdr-messaging}
#      and links them from         ~/.claude/skills/ for Claude Code
#
# After installing, restart the herdr-app window: shipped mods/layouts are
# rewritten on every start, so the panel only appears once the app re-reads
# layouts/main-work.json.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAMP="$(date +%Y%m%d%H%M%S)"

die() { echo "error: $*" >&2; exit 1; }

# --- locate the Windows-side herdr-app home --------------------------------
detect_app_home() {
  if [ -n "${HERDR_APP_HOME:-}" ]; then echo "$HERDR_APP_HOME"; return; fi
  # WSL: the app home lives under /mnt/c/Users/<name>/.config/herdr-app
  local c
  for c in /mnt/c/Users/*/.config/herdr-app "$HOME/.config/herdr-app"; do
    [ -d "$c" ] && { echo "$c"; return; }
  done
  echo "$HOME/.config/herdr-app"
}

APP_HOME="$(detect_app_home)"
AGENTS_SKILLS="${AGENTS_SKILLS:-$HOME/.agents/skills}"
CLAUDE_SKILLS="${CLAUDE_SKILLS:-$HOME/.claude/skills}"

echo "herdr-app home : $APP_HOME"
echo "agent skills   : $AGENTS_SKILLS"
[ -d "$APP_HOME" ] || die "no herdr-app home at $APP_HOME (set HERDR_APP_HOME)"

backup() { [ -e "$1" ] && cp -a "$1" "$1.bak-$STAMP" && echo "  backup $1.bak-$STAMP" || true; }

install_dir() {   # install_dir <src> <dst>
  local src="$1" dst="$2"
  [ -d "$src" ] || die "missing source $src"
  mkdir -p "$(dirname "$dst")"
  backup "$dst"
  rm -rf "$dst"
  cp -a "$src" "$dst"
  echo "  installed $dst"
}

echo
echo "mods:"
for m in work-panel tabs-work files-md; do
  install_dir "$SRC/mods/$m" "$APP_HOME/mods/$m"
done

echo
echo "layout:"
mkdir -p "$APP_HOME/layouts"
backup "$APP_HOME/layouts/main-work.json"
cp "$SRC/layouts/main-work.json" "$APP_HOME/layouts/main-work.json"
echo "  installed $APP_HOME/layouts/main-work.json"

echo
echo "skills:"
for s in worktree-session herdr-messaging; do
  install_dir "$SRC/install/skills/$s" "$AGENTS_SKILLS/$s"
  mkdir -p "$CLAUDE_SKILLS"
  ln -sfn "../../.agents/skills/$s" "$CLAUDE_SKILLS/$s"
  echo "  linked   $CLAUDE_SKILLS/$s"
done

cat <<'DONE'

installed.

next: restart the herdr-app window so the cloned layout is read again, e.g.
  herdr-app do window.close      # terminals live in herdr-core and survive
  herdr-app                      # reopen; layout = main-work

the Works tab sits in the top-right panel row next to Files and Changes.
updates: edit this repo, then re-run ./install.sh (it backs up what it replaces).
DONE
