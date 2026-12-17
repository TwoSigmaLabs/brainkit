#!/usr/bin/env bash
# PostToolUse Bash (gh issue create): when [board].enabled, tells the agent the exact gh project commands to put the new issue on the board.
# Thin wrapper: the logic lives in hooklib.py (post-issue). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" post-issue "$@"
