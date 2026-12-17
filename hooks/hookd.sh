#!/usr/bin/env bash
# hookd.sh <start|prompt|notify|stop|stopfail|denied|artifact|end>: session dispatcher (resume pointer on /clear and /compact, session state, notifications, denial log, artifact capture).
# Thin wrapper: the logic lives in hooklib.py (hookd). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" hookd "$@"
