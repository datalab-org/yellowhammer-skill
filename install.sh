#!/bin/sh
# Install the yellowhammer skill into the agent harnesses on this machine.
#
# The skill is entirely self-contained in skills/yellowhammer/, so installing
# means putting that one directory where each harness looks for skills.
set -eu

SRC="$(cd "$(dirname "$0")" && pwd)/skills/yellowhammer"
NAME=yellowhammer
MODE="${MODE:-auto}"
ACTION="${1:-install}"

# Claude Code is symlinked: verified to work, and a single source of truth
# matters while iterating. Codex and Pi are copied -- their skill discovery
# enumerates directories, and neither documents whether a symlinked directory is
# followed. Copying is the safe default; see docs/harnesses.md to re-test.
targets() {
  printf '%s\t%s\t%s\n' claude "$HOME/.claude/skills/$NAME"     link
  printf '%s\t%s\t%s\n' codex  "$HOME/.codex/skills/$NAME"      copy
  printf '%s\t%s\t%s\n' pi     "$HOME/.pi/agent/skills/$NAME"   copy
}

installed_by_us() {
  [ -L "$1" ] && [ "$(readlink "$1")" = "$SRC" ] && return 0
  [ -f "$1/.installed-from" ] && grep -qx "$SRC" "$1/.installed-from" && return 0
  return 1
}

do_install() {
  targets | while IFS="$(printf '\t')" read -r harness dest kind; do
    [ "$MODE" = auto ] || kind="$MODE"
    parent="$(dirname "$dest")"
    # Only install for a harness that is actually present, unless asked for all.
    if [ ! -d "$parent" ] && [ ! -d "$(dirname "$parent")" ] && [ "${ALL:-0}" != 1 ]; then
      printf '  skip   %-7s (not installed)\n' "$harness"; continue
    fi
    if [ -e "$dest" ] && ! installed_by_us "$dest"; then
      printf '  REFUSE %-7s %s exists and was not installed from this repo\n' "$harness" "$dest"
      printf '         remove it yourself, or re-run with FORCE=1\n'
      [ "${FORCE:-0}" = 1 ] || continue
    fi
    mkdir -p "$parent"
    rm -rf "$dest"
    if [ "$kind" = link ]; then
      ln -s "$SRC" "$dest"
      printf '  link   %-7s %s\n' "$harness" "$dest"
    else
      # Exclude the agent cache and any stray bytecode.
      (cd "$SRC" && tar cf - --exclude .datalab --exclude __pycache__ .) \
        | (mkdir -p "$dest" && cd "$dest" && tar xf -)
      printf '%s\n' "$SRC" > "$dest/.installed-from"
      date -u +%Y-%m-%dT%H:%M:%SZ >> "$dest/.installed-from"
      printf '  copy   %-7s %s\n' "$harness" "$dest"
    fi
  done
  printf '\nRestart your agent session: skills are enumerated at startup.\n'
}

do_status() {
  targets | while IFS="$(printf '\t')" read -r harness dest kind; do
    if [ ! -e "$dest" ]; then printf '  %-7s not installed\n' "$harness"; continue; fi
    if [ -L "$dest" ]; then printf '  %-7s symlink -> %s\n' "$harness" "$(readlink "$dest")"; continue; fi
    # Compare every tracked file, not just SKILL.md: editing dl.py or
    # _dlcore.py left copy-mode installs running stale code while reporting
    # themselves up to date, which is the exact failure this command exists
    # to catch.
    if diff -qr -x '.installed-from' -x '__pycache__' -x '.datalab' \
            "$SRC" "$dest" >/dev/null 2>&1; then
      printf '  %-7s copy, up to date\n' "$harness"
    else
      printf '  %-7s copy, STALE - run ./install.sh install\n' "$harness"
    fi
  done
}

do_uninstall() {
  targets | while IFS="$(printf '\t')" read -r harness dest kind; do
    if [ ! -e "$dest" ]; then continue; fi
    if installed_by_us "$dest"; then
      rm -rf "$dest"; printf '  removed %-7s %s\n' "$harness" "$dest"
    else
      printf '  kept    %-7s %s (not installed from this repo)\n' "$harness" "$dest"
    fi
  done
}

case "$ACTION" in
  install)   do_install ;;
  status)    do_status ;;
  uninstall) do_uninstall ;;
  *) echo "usage: $0 [install|status|uninstall]" >&2; exit 1 ;;
esac
