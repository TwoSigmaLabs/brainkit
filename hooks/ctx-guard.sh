#!/usr/bin/env bash
# ctx-guard.sh [hookEventName]: reads the statusline bridge claude-ctx-<sid>.json and warns at [context].warn_pct / critical_pct. No bridge file: does nothing.
# Thin wrapper: the logic lives in hooklib.py (ctx). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" ctx "$@"
