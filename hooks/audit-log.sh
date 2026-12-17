#!/usr/bin/env bash
# PostToolUse Bash (async): appends redacted commands to ~/.brainkit/logs/command-audit.jsonl, rotating at 20 MB. Off unless [hooks].audit_log.
# Thin wrapper: the logic lives in hooklib.py (audit). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" audit "$@"
