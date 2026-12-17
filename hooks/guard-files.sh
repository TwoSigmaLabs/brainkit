#!/usr/bin/env bash
# PreToolUse Edit|Write|MultiEdit|NotebookEdit: blocks .env* and key files, and new content that looks like a secret.
# Thin wrapper: the logic lives in hooklib.py (files). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" files "$@"
