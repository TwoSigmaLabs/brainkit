#!/usr/bin/env bash
# PreToolUse Bash (git commit): issue-reference rule when [git].require_issue_ref, gitleaks on staged files when installed.
# Thin wrapper: the logic lives in hooklib.py (commit). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" commit "$@"
