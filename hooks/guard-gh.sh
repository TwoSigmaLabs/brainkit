#!/usr/bin/env bash
# PreToolUse Bash (gh): blocks gh writes outside [git].allowed_owners (when set) and writes to template repos.
# Thin wrapper: the logic lives in hooklib.py (gh). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" gh "$@"
