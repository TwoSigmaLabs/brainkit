#!/usr/bin/env bash
# PreToolUse Bash: blocks rm -rf on / or ~, force-push to protected branches, curl|sh, DROP via SQL clients, shell writes to .env*; asks on reset --hard on a protected branch.
# Thin wrapper: the logic lives in hooklib.py (bash). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" bash "$@"
