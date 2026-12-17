#!/bin/bash
# session_key.sh [--json] — identify THIS agent session (Claude Code or Codex).
#
# Prints shell-safe KEY=value lines (eval-able) or one JSON object with --json:
#   agent sid sid8 title pid cwd started ctx_used_pct source
# Claude order: $CLAUDE_CODE_SESSION_ID / $CLAUDE_SESSION_ID → walk `ps -o ppid=` from $$ to the `claude`
#   process and match ~/.claude/cockpit/<sid>.json by its pid field (only if a statusline or
#   dashboard writes those files; optional) → "unknown-<ts>".
# Codex order: $CODEX_THREAD_ID → newest ~/.codex/sessions/**/rollout-*.jsonl whose
#   session_meta cwd == $PWD.
# ctx_used_pct comes ONLY from $TMPDIR/claude-ctx-<THIS sid>.json, written by a statusline
# bridge if one is installed (never another session's file); empty otherwise.
# Read-only. Env CLAUDE_HOME / CODEX_HOME override ~/.claude / ~/.codex (tests).
set -euo pipefail
JSON=0; [ "${1:-}" = "--json" ] && JSON=1
CH="${CLAUDE_HOME:-$HOME/.claude}"; XH="${CODEX_HOME:-$HOME/.codex}"
AGENT=""; SID=""; PID=""; SRC=""

# Claude: walk up to the claude process (needed for pid/started even when the env var is set).
p=$$
for _ in 1 2 3 4 5 6 7 8 9 10; do
  c=$(ps -o comm= -p "$p" 2>/dev/null | xargs basename 2>/dev/null || true)
  if [ "$c" = "claude" ]; then PID=$p; AGENT=claude; break; fi
  if [ "$c" = "codex" ] && [ -z "$AGENT" ]; then AGENT=codex; PID=$p; break; fi
  p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ' || true)
  [ -z "$p" ] || [ "$p" = 1 ] && break
done
[ -z "$PID" ] && [ -n "${CLAUDE_PID:-}" ] && PID=$CLAUDE_PID

if [ -n "${CLAUDE_CODE_SESSION_ID:-${CLAUDE_SESSION_ID:-}}" ]; then
  AGENT=claude; SID=${CLAUDE_CODE_SESSION_ID:-$CLAUDE_SESSION_ID}; SRC=env
elif [ -n "${CODEX_THREAD_ID:-}" ]; then
  AGENT=codex; SID=$CODEX_THREAD_ID; SRC=env
elif [ "$AGENT" != codex ] && [ -n "$PID" ] && [ -d "$CH/cockpit" ]; then
  AGENT=claude
  SID=$(python3 - "$CH/cockpit" "$PID" <<'PY' || true
import json, sys, pathlib
best = None
for f in pathlib.Path(sys.argv[1]).glob("*.json"):
    try:
        d = json.loads(f.read_text())
    except Exception:
        continue
    if str(d.get("pid", "")) == sys.argv[2]:
        ts = d.get("ts") or 0
        if best is None or ts > best[0]:
            best = (ts, d.get("session_id") or f.stem)
print(best[1] if best else "")
PY
)
  [ -n "$SID" ] && SRC=cockpit
fi
if [ -z "$SID" ] && [ -d "$XH/sessions" ] && { [ "$AGENT" = codex ] || [ -z "$PID" ]; }; then
  SID=$(python3 - "$XH/sessions" "$PWD" <<'PY' || true
import json, sys, pathlib
root, cwd = pathlib.Path(sys.argv[1]), sys.argv[2]
files = sorted(root.glob("**/rollout-*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)[:200]
for f in files:
    try:
        first = json.loads(f.open().readline())
    except Exception:
        continue
    pl = first.get("payload") or {}
    if pl.get("cwd") == cwd:
        print(pl.get("id") or pl.get("session_id") or ""); break
PY
)
  [ -n "$SID" ] && { AGENT=codex; SRC=codex-rollout; }
fi
[ -z "$SID" ] && { SID="unknown-$(date +%Y%m%dT%H%M%S)"; SRC=fallback; AGENT=${AGENT:-unknown}; }

python3 - "$JSON" "$AGENT" "$SID" "$PID" "$SRC" "$CH" "$PWD" <<'PY'
import json, os, shlex, subprocess, sys, tempfile, pathlib, re
as_json, agent, sid, pid, src, ch, cwd = sys.argv[1:8]
slug = re.sub(r"[^A-Za-z0-9]", "-", cwd)
title = ""
for proj in [pathlib.Path(ch, "projects", slug)] + list(pathlib.Path(ch, "projects").glob("*")):
    f = proj / sid / "custom-title.json"
    if f.is_file():
        try:
            title = json.loads(f.read_text()).get("customTitle", "")
        except Exception:
            pass
        break
cock = pathlib.Path(ch, "cockpit", sid + ".json")
cockd = {}
if cock.is_file():
    try:
        cockd = json.loads(cock.read_text())
    except Exception:
        pass
if not title:
    title = (cockd.get("task") or "")[:80]
started = ""
if pid:
    try:
        lst = subprocess.run(["ps", "-o", "lstart=", "-p", pid], capture_output=True, text=True).stdout.strip()
        if lst:
            from datetime import datetime
            started = datetime.strptime(" ".join(lst.split()), "%a %d %b %H:%M:%S %Y").astimezone().isoformat(timespec="seconds")
    except Exception:
        started = ""
ctx = ""
dirs = {os.environ.get("TMPDIR", ""), tempfile.gettempdir(), "/tmp"}
try:
    dirs.add(subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True).stdout.strip())
except Exception:
    pass
for d in filter(None, dirs):
    f = pathlib.Path(d, f"claude-ctx-{sid}.json")
    if f.is_file():
        try:
            ctx = str(json.loads(f.read_text()).get("used_pct", ""))
        except Exception:
            pass
        break
out = {"agent": agent, "sid": sid, "sid8": sid[:8], "title": title, "pid": pid,
       "cwd": cockd.get("cwd") or cwd, "started": started, "ctx_used_pct": ctx, "source": src}
if as_json == "1":
    print(json.dumps(out))
else:
    for k, v in out.items():
        print(f"{k}={shlex.quote(str(v))}")
PY
