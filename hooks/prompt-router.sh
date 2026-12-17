#!/usr/bin/env bash
# UserPromptSubmit: scoped-permission reminder, /close-session on close phrases, tracker checkpoint nudge when [tracker].kind != none.
# Thin wrapper: the logic lives in hooklib.py (prompt). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" prompt "$@"
