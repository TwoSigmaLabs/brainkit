#!/usr/bin/env bash
# PreToolUse Bash (git worktree add): enforces ../<repo>-<slug>-wt sibling worktrees; off when [brain].hub is empty.
# Thin wrapper: the logic lives in hooklib.py (worktree). Hook JSON on stdin. Paths resolve from this file's location.
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/hooklib.py" worktree "$@"
