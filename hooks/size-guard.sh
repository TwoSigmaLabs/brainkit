#!/usr/bin/env bash
# PostToolUse Edit|Write on MEMORY.md / now.md: warns when the always-loaded files pass their size budget.
# Thin wrapper: the logic lives in hooklib.py (size). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" size "$@"
