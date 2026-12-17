#!/usr/bin/env bash
# notify.sh <cat> <title> <body> <sid>: desktop (terminal-notifier, osascript, notify-send) and optional ntfy phone push, with dedupe and quiet hours.
# Thin wrapper: the logic lives in hooklib.py (notify). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" notify "$@"
