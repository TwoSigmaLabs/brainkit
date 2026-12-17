#!/usr/bin/env bash
# brainkit installer. Run it from a clone (bash install.sh), or piped from the raw GitHub URL.
# Checks git and python3 >= 3.11, clones or updates the kit at ~/.brainkit when it is not
# running from a checkout, then hands over to `brainkit.py install` with your arguments.
set -euo pipefail
REPO_URL="${BRAINKIT_REPO:-https://github.com/TwoSigmaLabs/brainkit}"
DEST="${BRAINKIT_HOME:-$HOME/.brainkit}"

command -v git >/dev/null 2>&1 || { echo "brainkit: git is required" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "brainkit: python3 (3.11+) is required" >&2; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "brainkit: python3 is $(python3 -V 2>&1); 3.11 or newer is required" >&2; exit 1; }

SRC="${BASH_SOURCE[0]:-}"
DIR=""
if [ -n "$SRC" ] && [ -f "$SRC" ]; then
  DIR="$(cd "$(dirname "$SRC")" && pwd)"
fi
if [ -z "$DIR" ] || [ ! -f "$DIR/brainkit.py" ]; then
  # piped into bash: no checkout next to us
  if [ -d "$DEST/.git" ]; then
    echo "brainkit: updating $DEST"
    git -C "$DEST" pull --ff-only -q
  else
    echo "brainkit: cloning $REPO_URL to $DEST"
    git clone -q "$REPO_URL" "$DEST"
  fi
  DIR="$DEST"
fi
# stdin may be the download pipe; give prompts the terminal when there is one
if [ ! -t 0 ] && { : < /dev/tty; } 2>/dev/null; then exec < /dev/tty; fi
exec python3 "$DIR/brainkit.py" install "$@"
