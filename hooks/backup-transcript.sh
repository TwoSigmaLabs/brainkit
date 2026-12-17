#!/usr/bin/env bash
# backup-transcript.sh <reason> | --prune: gzips the transcript into ~/.brainkit/transcript-backups. Off unless [hooks].backup_transcript.
# Thin wrapper: the logic lives in hooklib.py (backup). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" backup "$@"
