#!/usr/bin/env bash
# PostToolUse Artifact: copies each published Artifact page into <brain>/artifacts/ with meta.json and an INDEX.md line.
# Thin wrapper: the logic lives in hooklib.py (artifact). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" artifact "$@"
