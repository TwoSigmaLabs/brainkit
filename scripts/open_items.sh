#!/bin/bash
# open_items.sh [--json] [--sid SID] [--include-wt] [--no-cloud] [--since ISO | --all]
# Default scope: items touched since this session started (dirty files modified, branch heads
# committed, PRs in those repos). --all lists everything.
# Everything left open at the end of a session, numbered, for close-session's one question:
#   todo     this session's todos/tasks (~/.claude/todos/<sid>*.json, ~/.claude/tasks/session-<sid8>/)
#   dirty    checkouts with uncommitted changes: every repo in [brain].hub when set (canonical
#            repos + cwd; *-wt only with --include-wt), else only the cwd repo
#   ahead    local branches ahead of their upstream (unpushed commits)
#   pr       open PRs authored by me (gh search prs), per [git].allowed_owners when set
#   running  rows from running_work.sh
# Read-only: git runs with --no-optional-locks (never rewrites an index), no fetch.
set -euo pipefail
HERE="$(cd "$(dirname "$(python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "${BASH_SOURCE[0]}")")" && pwd)"
exec python3 - "$HERE" "$@" <<'PY'
import argparse, json, os, pathlib, re, subprocess, sys

here = pathlib.Path(sys.argv[1])
ap = argparse.ArgumentParser(prog="open_items.sh")
ap.add_argument("--json", action="store_true")
ap.add_argument("--sid")
ap.add_argument("--include-wt", action="store_true")
ap.add_argument("--no-cloud", action="store_true")
ap.add_argument("--since", help="ISO time; default = this session's start. Only items touched after it")
ap.add_argument("--all", action="store_true", help="ignore --since: every dirty repo, unpushed branch, open PR")
a = ap.parse_args(sys.argv[2:])
sys.path.insert(0, str(here.parent / "lib"))
from brainkit_config import cfg, hub_path
HUB = hub_path()
OWNERS = [str(o) for o in cfg()["git"].get("allowed_owners") or []]
CH = pathlib.Path(os.environ.get("CLAUDE_HOME") or pathlib.Path.home() / ".claude")
items, skipped = [], []


def run(cmd, t=20, cwd=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=t, cwd=cwd)
        return r.returncode, r.stdout, r.stderr
    except Exception as e:
        return 99, "", str(e)


def git(d, *args):
    return run(["git", "--no-optional-locks", "-C", str(d), *args], 15)


def add(kind, item, where="", suggest=""):
    items.append({"n": len(items) + 1, "kind": kind, "item": item, "where": where, "suggest": suggest})


me = {}
rc, out, _ = run([str(here / "session_key.sh"), "--json"])
try:
    me = json.loads(out)
except Exception:
    pass
sid = a.sid or me.get("sid", "")
from datetime import datetime
since_s = a.since or me.get("started") or ""
SINCE = 0 if a.all or not since_s else datetime.fromisoformat(since_s).timestamp()
touched = set()

# todos ---------------------------------------------------------------------------------------
if sid and not sid.startswith("unknown"):
    files = list((CH / "todos").glob(f"{sid}*.json")) + list((CH / "tasks" / f"session-{sid[:8]}").glob("*.json"))
    for f in files:
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        for t in d if isinstance(d, list) else [d]:
            if isinstance(t, dict) and t.get("status") not in ("completed", "deleted", "done"):
                add("todo", t.get("content") or t.get("subject") or t.get("title") or str(t)[:100], str(f),
                    "do now / leave in now.md")

# repos ---------------------------------------------------------------------------------------
dirs = []
for d in sorted(HUB.iterdir()) if HUB and HUB.is_dir() else []:
    if d.is_dir() and (d / ".git").exists() and (a.include_wt or not d.name.endswith("-wt")):
        dirs.append(d)
if HUB and (HUB / ".git").exists():
    dirs.insert(0, HUB)
rc, top, _ = run(["git", "rev-parse", "--show-toplevel"], 5)
if rc == 0 and top.strip() and pathlib.Path(top.strip()) not in dirs:
    dirs.append(pathlib.Path(top.strip()))
seen_common = set()
for d in dirs:
    common = git(d, "rev-parse", "--path-format=absolute", "--git-common-dir")[1].strip()
    if common in seen_common and d != HUB:
        continue  # a second checkout of the same repo
    seen_common.add(common)
    nwo = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(\.git)?$", git(d, "remote", "get-url", "origin")[1].strip())
    nwo = nwo.group(1) if nwo else ""
    rc, st, _ = git(d, "status", "--porcelain", "--untracked-files=normal")
    lines = [l for l in st.rstrip("\n").splitlines() if l.strip()]
    if rc == 0 and lines:
        paths = [l[3:].split(" -> ")[-1].strip('"') for l in lines]
        newest = max([(d / p).stat().st_mtime for p in paths if (d / p).exists()] + [0])
        if newest >= SINCE:
            touched.add(nwo)
            br = git(d, "branch", "--show-current")[1].strip()
            add("dirty", f"{d.name} ({br or 'detached'}): {len(lines)} changed — " + ", ".join(paths[:4])
                + (" …" if len(lines) > 4 else ""), str(d), "commit+PR (needs issue) / leave / drop")
    rc, refs, _ = git(d, "for-each-ref", "--format=%(refname:short)\t%(upstream:short)\t%(upstream:track)\t%(committerdate:unix)\t%(objectname)", "refs/heads")
    for ln in refs.splitlines():
        br, up, track, ts, sha = (ln.split("\t") + [""] * 5)[:5]
        m = re.search(r"ahead (\d+)", track)
        if not m or int(ts or 0) < SINCE:
            continue
        if git(d, "branch", "-r", "--contains", sha)[1].strip():
            continue  # head already on some remote branch: pushed under another name
        touched.add(nwo)
        add("ahead", f"{d.name} {br}: {m.group(1)} unpushed commit(s) vs {up}", str(d), "push (never force) / leave")

# PRs -----------------------------------------------------------------------------------------
if not a.no_cloud:
    for owner in OWNERS or [None]:
        rc, out, err = run(["gh", "search", "prs", "--author", "@me", "--state", "open",
                            *(["--owner", owner] if owner else []),
                            "--limit", "50", "--json", "repository,number,title,updatedAt,isDraft,url"], 30)
        if rc != 0:
            skipped.append(f"gh search prs {owner}: {(err.strip().splitlines() or ['error'])[-1][:120]}")
            continue
        for p in json.loads(out or "[]"):
            nwo = p["repository"].get("nameWithOwner") or p["repository"].get("name")
            if SINCE and nwo not in touched:
                continue
            add("pr", f"{nwo}#{p['number']} {'[draft] ' if p.get('isDraft') else ''}{p['title'][:70]} (updated {p['updatedAt'][:10]})",
                p["url"], "leave in now.md / merge (asks) / close")

# running -------------------------------------------------------------------------------------
rw = [str(here / "running_work.sh"), "--json"] + (["--sid", sid] if sid else []) + (["--no-cloud"] if a.no_cloud else [])
rc, out, err = run(rw, 120)
try:
    for r in json.loads(out)["rows"]:
        add("running", f"{r['kind']}:{r['id']} {r['what'][:90]}", r["output"], "record re-attach in handoff (never wait)")
except Exception:
    skipped.append("running_work.sh: " + (err.strip()[:120] or "no output"))

if a.json:
    print(json.dumps({"session": me.get("sid8", ""), "items": items, "skipped": skipped}, indent=1))
else:
    print(f"# open items · session {me.get('sid8', '?')} · since {'all time' if not SINCE else since_s} · {len(items)} item(s)")
    if items:
        print("| n | kind | item | where | options |")
        print("|---|---|---|---|---|")
        for i in items:
            print(f"| {i['n']} | {i['kind']} | {i['item'].replace('|', '/')} | {i['where']} | {i['suggest']} |")
    for s in skipped:
        print(f"skipped: {s}")
PY
