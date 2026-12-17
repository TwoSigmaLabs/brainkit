#!/usr/bin/env bash
# PostToolUse: after a milestone command (gh pr merge, ...) or a tracker item set to done, asks for /close-session --milestone.
# Thin wrapper: the logic lives in hooklib.py (milestone). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" milestone "$@"
