#!/bin/bash
# running_work.sh [--json] [--sid SID] [--repo DIR] [--all-sessions] [--no-cloud]
# Lists work that is still running and must NOT be waited on before a checkpoint:
#   Workflows (journals of this session), background Agents, background shells (children of
#   the claude pid), in-progress GitHub Actions runs of the cwd repo, `codex exec` processes,
#   Claude crons. Workflow journals are found under ~/.claude/projects/*/<sid>/**/workflows/.
#   Extension point: add your own cloud probes (build systems, job queues) as extra sections.
# Columns: id · what · started · expected finish · how to check · how to re-attach · output path
# Read-only. Every external call has a timeout; a failing source is reported as "skipped".
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$HERE" "$@" <<'PY'
import argparse, json, os, pathlib, re, subprocess, sys, time
from datetime import datetime, timezone

here = sys.argv[1]
ap = argparse.ArgumentParser(prog="running_work.sh")
ap.add_argument("--json", action="store_true")
ap.add_argument("--sid")
ap.add_argument("--repo", default=os.getcwd())
ap.add_argument("--all-sessions", action="store_true", help="workflows/agents of every session")
ap.add_argument("--no-cloud", action="store_true", help="skip gh calls")
a = ap.parse_args(sys.argv[2:])
CH = pathlib.Path(os.environ.get("CLAUDE_HOME") or pathlib.Path.home() / ".claude")
NOW = time.time()
rows, skipped = [], []


def sh(cmd, t=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=t)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:  # missing binary, timeout
        return 99, "", str(e)


def iso(ts):
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="minutes") if ts else "?"


def add(**k):
    rows.append({c: k.get(c, "") for c in ("kind", "id", "what", "started", "expected_finish",
                                            "check", "reattach", "output")})


me = {}
rc, out, _ = sh([os.path.join(here, "session_key.sh"), "--json"])
if rc == 0:
    try:
        me = json.loads(out)
    except Exception:
        pass
sid = a.sid or me.get("sid", "")
cpid = me.get("pid", "")

# 1. Workflows ----------------------------------------------------------------------------
pat = "*" if a.all_sessions or not sid or sid.startswith("unknown") else sid
for j in sorted(CH.glob(f"projects/*/{pat}/**/workflows/wf_*/journal.jsonl")):
    run = j.parent.name
    sess_dir = next(p for p in j.parents if p.parent.parent == CH / "projects")
    meta_f = sess_dir / "workflows" / f"{run}.json"
    meta = {}
    if meta_f.is_file():
        try:
            meta = json.loads(meta_f.read_text())
        except Exception:
            pass
    status = meta.get("status") or ""
    started, done = set(), set()
    for ln in j.read_text(errors="replace").splitlines():
        try:
            d = json.loads(ln)
        except Exception:
            continue
        if d.get("type") == "started":
            started.add(d.get("key"))
        elif d.get("type") == "result":
            done.add(d.get("key"))
    age = NOW - j.stat().st_mtime
    if not status:
        status = "running" if age < 3600 else f"idle {int(age // 3600)}h (no state file: killed or still running)"
    if status in ("completed", "succeeded", "done") and not a.all_sessions:
        continue
    t0 = (meta.get("startTime") or 0) / 1000 or j.stat().st_ctime
    eta = "?"
    if done and len(started) > len(done) and status == "running":
        per = (NOW - t0) / len(done)
        eta = iso(NOW + per * (len(started) - len(done))) + " (est., started units only)"
    script = meta.get("scriptPath") or "<scriptPath from the launch call>"
    add(kind="workflow", id=run,
        what=f"{meta.get('workflowName', 'workflow')} [{status}] {len(done)} done / {len(started)} started",
        started=iso(t0), expected_finish=eta,
        check=f"python3 -c 'import json;[print(json.loads(l).get(\"type\"),json.loads(l).get(\"label\")) for l in open(\"{j}\")]' | tail",
        reattach=(f"same session: TaskOutput {meta['taskId']} | " if meta.get("taskId") else "")
        + f"Workflow({{scriptPath:\"{script}\", resumeFromRunId:\"{run}\"}}) only after TaskStop/killed",
        output=str(j.parent))

# 2. Background agents of this session -------------------------------------------------------
if sid and not sid.startswith("unknown"):
    for m in sorted(CH.glob(f"projects/*/{sid}/subagents/agent-*.meta.json")):
        jl = m.with_name(m.name.replace(".meta.json", ".jsonl"))
        if not jl.is_file() or NOW - jl.stat().st_mtime > 900:
            continue  # quiet >15 min: finished (or stalled; see its output)
        try:
            meta = json.loads(m.read_text())
        except Exception:
            meta = {}
        aid = m.name.split(".")[0].replace("agent-", "")
        add(kind="agent", id=aid,
            what=f"{meta.get('agentType', 'agent')}/{meta.get('model', '?')}: {meta.get('description', '')}",
            started=iso(m.stat().st_ctime), expected_finish="? (task notification arrives)",
            check=f"tail -c 2000 '{jl}'", reattach=f"same session: SendMessage/TaskOutput {aid}; after /clear: read the output",
            output=str(jl))

# 3. Background shells: children of the claude pid, minus our own ancestry ---------------------
rc, out, _ = sh(["ps", "-A", "-o", "pid=,ppid=,etime=,command="])
procs = []
for ln in out.splitlines():
    p = ln.split(None, 3)
    if len(p) == 4:
        procs.append(p)
anc, p = set(), str(os.getpid())
par = {x[0]: x[1] for x in procs}
while p in par and p not in anc:
    anc.add(p)
    p = par[p]


def etime_s(e):
    d, _, hms = e.rpartition("-")
    parts = [int(x) for x in hms.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return (int(d) if d else 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


if cpid:
    for pid, ppid, et, cmd in procs:
        if ppid != cpid or pid in anc or "shell-snapshots" not in cmd:
            continue
        m = re.search(r"eval '(.*)", cmd)
        what = (m.group(1) if m else cmd)[:120]
        add(kind="shell", id=f"pid {pid}", what=what + "  (bg shell, or another agent's foreground call)",
            started=iso(NOW - etime_s(et)), expected_finish="?",
            check=f"ps -o pid,etime,command -p {pid}", reattach="same session: BashOutput/TaskOutput; after /clear: outputs are lost unless redirected to a file",
            output="?")

# 4. codex exec --------------------------------------------------------------------------------
for pid, ppid, et, cmd in procs:
    if re.search(r"(^|/)codex\s+(.*\s)?exec(\s|$)", cmd) and "running_work" not in cmd:
        add(kind="codex", id=f"pid {pid}", what=cmd[:140], started=iso(NOW - etime_s(et)),
            expected_finish="?", check=f"ps -o pid,etime -p {pid}",
            reattach="cannot attach; read its -o/--output-last-message file or ~/.codex/sessions rollout", output="?")

# 5. GitHub Actions runs of the cwd repo -------------------------------------------------------
if not a.no_cloud:
    rc, url, _ = sh(["git", "-C", a.repo, "remote", "get-url", "origin"], 5)
    m = re.search(r"github\.com[:/]([^/]+/[^/.\s]+)", url or "")
    if m:
        nwo = m.group(1)
        for st in ("in_progress", "queued"):
            rc, out, err = sh(["gh", "run", "list", "-R", nwo, "--status", st, "--limit", "10", "--json",
                               "databaseId,displayTitle,workflowName,createdAt,url,headBranch"], 25)
            if rc != 0:
                skipped.append(f"gh run list {nwo}: {err.strip()[:120]}")
                break
            for r in json.loads(out or "[]"):
                add(kind="gh-run", id=str(r["databaseId"]), what=f"{nwo} {r['workflowName']} [{st}] {r['headBranch']}: {r['displayTitle'][:60]}",
                    started=r["createdAt"], expected_finish="?", check=f"gh run view {r['databaseId']} -R {nwo}",
                    reattach=f"gh run watch {r['databaseId']} -R {nwo} --exit-status", output=r["url"])
    else:
        skipped.append(f"gh runs: {a.repo} has no github origin")

# 6. Claude crons -----------------------------------------------------------------------------
cd = CH / "crons"
if cd.is_dir():
    for f in sorted(cd.iterdir()):
        add(kind="cron", id=f.name, what="claude cron", started=iso(f.stat().st_mtime), expected_finish="recurring",
            check=f"cat '{f}'", reattach="CronList", output=str(f))
skipped.append("Monitors: not discoverable from disk; list them from this session's memory (Monitor ids)")

if a.json:
    print(json.dumps({"session": me, "rows": rows, "skipped": skipped}, indent=1))
else:
    print(f"# running work · session {me.get('sid8', '?')} · claude pid {cpid or '?'} · {len(rows)} item(s)")
    if rows:
        print("| id | what | started | expected finish | how to check | how to re-attach | output |")
        print("|---|---|---|---|---|---|---|")
        for r in rows:
            cells = [f"{r['kind']}:{r['id']}", r["what"], r["started"], r["expected_finish"],
                     f"`{r['check']}`", r["reattach"], r["output"]]
            print("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    else:
        print("nothing running")
    for s in skipped:
        print(f"skipped: {s}")
PY
