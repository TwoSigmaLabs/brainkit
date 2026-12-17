#!/usr/bin/env bash
# Regenerate everything derived in the brain: INDEX.md (when a hub is set) + MEMORY.md brain
# blocks, then the memq index. Idempotent; serialized by <brain>/.locks/rebuild.lock (exit 75 if
# another rebuild holds it >120 s). Env BRAIN_DIR / HUB_DIR / CLAUDE_PROJECTS_DIR pass through.
set -euo pipefail
S="$(cd "$(dirname "$(python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "${BASH_SOURCE[0]}")")" && pwd)"
BRAIN="$(python3 -c 'import sys;sys.path.insert(0,sys.argv[1]);from brainkit_config import brain_path;print(brain_path())' "$S/../lib")"
mkdir -p "$BRAIN/.locks"
exec python3 "$S/withlock.py" "$BRAIN/.locks/rebuild.lock" -t 120 -- bash -c '
  set -euo pipefail
  a=$(python3 "$1/build_index.py" "${@:2}" | tail -1)
  b=$(python3 "$1/memq" index 2>/dev/null | tail -1)
  echo "brain_rebuild ok | ${a} | ${b}"
' _ "$S" "$@"
