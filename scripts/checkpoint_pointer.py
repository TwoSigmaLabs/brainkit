#!/usr/bin/env python3
"""Resume pointers and thread handoff bookkeeping for safai / safai-resume / close-session.

  checkpoint_pointer.py thread-id --topic T [--cwd D]        print <repo>--<topic> for this cwd
  checkpoint_pointer.py scaffold --topic T [--cwd D]         print handoff frontmatter (prefilled)
  checkpoint_pointer.py write --thread ID --summary S --resume R [--handoff P] [--cwd D] [--sid S]
        LATEST/<cwd-slug>.json (+ canonical repo slug for a worktree), LATEST/sid-<sid8>.json
        (this session's own pointer, same JSON + cwd_slug) and a line in INDEX.jsonl
  checkpoint_pointer.py show [--name X] [--sid S] [--cwd D] [--json]
        the pointer to resume. Order: --name; this session's sid-<sid8>.json; the cwd pointer, but
        only when at most one live thread matches the cwd (else exit 2 + the list of live threads);
        worktree -> canonical slug. Exit 0 found, 1 none, 2 ambiguous.
  checkpoint_pointer.py candidates [--name X] [--sid S] [--cwd D] [--json]
        ranked: explicit name > this session's pointer > cwd pointer (only if unambiguous) >
        same session id > same repo+branch > open threads in repo by updated
  checkpoint_pointer.py mark-resumed --by SID8 [--thread ID] [--cwd D]
        pointers (cwd + sid files) of that thread -> resumed + handoff frontmatter status "resumed-by SID8"
  checkpoint_pointer.py supersede --thread ID --by SID8
        before rewriting handoff.md: older live handoff.md (other session) is copied to
        threads/<id>/history/<ts>_<sid8>.md; every older live handoff*.md gets
        status superseded + superseded_by; active pointers to the thread from other cwds too
  checkpoint_pointer.py log --thread ID [--file F]           new threads/<id>/log/<ts>_<sid8>.md (stdin)
  checkpoint_pointer.py set-fm FILE key=value [...]          edit frontmatter keys in place
  checkpoint_pointer.py archive --thread ID [--status done]  handoff → archive/YYYY-MM/<id>--handoff.md
  checkpoint_pointer.py condense [--days 7] [--since ISO] [--dry-run]
        archive status-done handoffs older than N days; skip files touched after --since
        (this session's start) by another session. Never deletes.

cwd-slug = path with every non [A-Za-z0-9] char → "-" (same as Claude project dirs and hookd.sh).
Brain folder from brainkit.toml; env BRAIN_DIR overrides it (tests). Repo-id -> vocab project
mapping: [index].project_aliases (e.g. { my_long_repo = "short" }). Writes are atomic and serialized by
brain/.locks/checkpoints.lock.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "lib"))
from withlock import locked  # noqa: E402
from brainkit_config import brain_path, cfg, hub_path  # noqa: E402

BRAIN = brain_path()
HUB = hub_path() or Path("/nonexistent-brainkit-hub")
CP = BRAIN / "checkpoints"
LATEST = CP / "LATEST"
INDEX = CP / "INDEX.jsonl"
THREADS = BRAIN / "threads"
LOCK = BRAIN / ".locks" / "checkpoints.lock"
FM_ORDER = ["name", "description", "tags", "status", "updated", "repo", "cwd", "git_root", "branch",
            "session_id", "topic", "supersedes", "superseded_by"]


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def slug(p):
    return re.sub(r"[^A-Za-z0-9]", "-", str(p))


def git(cwd, *args):
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


PROJECT_MAP = {str(k): str(v) for k, v in (cfg()["index"].get("project_aliases") or {}).items()}


def vocab_project(repo_id):
    try:
        vocab = json.loads((BRAIN / "index" / "vocab.json").read_text()).get("project", [])
    except Exception:
        vocab = []
    if repo_id in PROJECT_MAP:
        return PROJECT_MAP[repo_id]
    if repo_id in vocab:
        return repo_id
    for v in sorted(vocab, key=len, reverse=True):
        if v in repo_id:
            return v
    return "hub"


def repo_info(cwd):
    cwd = str(Path(cwd).resolve())
    top = git(cwd, "rev-parse", "--show-toplevel")
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    canon = str(Path(common).parent) if common else ""
    url = git(cwd, "remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(\.git)?$", url)
    if canon:
        name = Path(canon).name
    elif Path(cwd) == HUB.resolve():
        name = "hub"
    elif cwd == str(Path.home()):
        name = "home"
    else:
        name = Path(cwd).name
    if canon and Path(canon).resolve() == HUB.resolve():
        name = "hub"
    rid = re.sub(r"[^a-z0-9._]+", "-", name.lower()).strip("-") or "misc"
    return {"cwd": cwd, "git_root": top, "canonical": canon, "repo_id": rid,
            "repo": m.group(1) if m else "", "branch": git(cwd, "branch", "--show-current")}


def session():
    try:
        out = subprocess.run([str(HERE / "session_key.sh"), "--json"], capture_output=True, text=True, timeout=20).stdout
        return json.loads(out)
    except Exception:
        return {"sid": "unknown-" + time.strftime("%Y%m%dT%H%M%S"), "sid8": "unknown"}


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def read_fm(path):
    text = Path(path).read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    fm, order = {}, []
    if m:
        for ln in m.group(1).splitlines():
            if ":" in ln and not ln.startswith((" ", "-")):
                k, v = ln.split(":", 1)
                fm[k.strip()] = v.strip()
                order.append(k.strip())
        body = text[m.end():]
    else:
        body = text
    return fm, order, body


def write_fm(path, fm, order, body):
    keys = order + [k for k in fm if k not in order]
    head = "\n".join(f"{k}: {fm[k]}" for k in keys)
    write_atomic(Path(path), f"---\n{head}\n---\n{body}")


def set_fm(path, **kv):
    fm, order, body = read_fm(path)
    fm.update({k: str(v) for k, v in kv.items()})
    write_fm(path, fm, order, body)


def pointer_slugs(info):
    s = [slug(info["cwd"])]
    if info["canonical"] and slug(info["canonical"]) not in s:
        s.append(slug(info["canonical"]))
    return s


def append_index(rec):
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    with open(INDEX, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------------------------
def cmd_thread_id(a):
    info = repo_info(a.cwd)
    topic = re.sub(r"[^a-z0-9._]+", "-", a.topic.lower()).strip("-")
    print(f"{info['repo_id']}--{topic}")


def cmd_scaffold(a):
    info, me = repo_info(a.cwd), session()
    topic = re.sub(r"[^a-z0-9._]+", "-", a.topic.lower()).strip("-")
    tid = f"{info['repo_id']}--{topic}"
    old = THREADS / tid / "handoff.md"
    sup = ""
    if old.is_file():
        fm, _, _ = read_fm(old)
        if fm.get("session_id") and fm.get("session_id") != me.get("sid"):
            sup = f"history/{fm.get('updated', '')[:10]}_{fm.get('session_id', '')[:8]}.md"
    proj = vocab_project(info["repo_id"])
    print(f"""---
name: {tid}
description: <one line a search would hit: what this thread is and where it stands>
tags: [project:{proj}, kind:checkpoint]
status: live
updated: {now_iso()}
repo: {info['repo']}
cwd: {info['cwd']}
git_root: {info['git_root']}
branch: {info['branch']}
session_id: {me.get('sid', '')}
topic: {topic}
supersedes: {sup}
---""")
    print(f"# thread dir: {THREADS / tid}", file=sys.stderr)


def cmd_write(a):
    info, me = repo_info(a.cwd), session()
    handoff = Path(a.handoff) if a.handoff else THREADS / a.thread / "handoff.md"
    if not handoff.is_file():
        sys.exit(f"handoff not found: {handoff}")
    sid = resolve_sid(a.sid) if a.sid else (me.get("sid", "") if not me.get("sid", "").startswith("unknown") else "")
    rec = {"thread": a.thread, "handoff": str(handoff.resolve()), "summary": a.summary,
           "resume_one_liner": a.resume, "session_id": sid or me.get("sid", ""), "cwd": info["cwd"],
           "branch": info["branch"], "written": now_iso(), "status": "active"}
    with locked(str(LOCK)):
        for s in pointer_slugs(info):
            write_atomic(LATEST / f"{s}.json", json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
            print(LATEST / f"{s}.json")
        if sid:
            sf = sid_pointer_file(sid[:8])
            write_atomic(sf, json.dumps({**rec, "cwd_slug": slug(info["cwd"])}, indent=1, ensure_ascii=False) + "\n")
            print(sf)
        append_index({**rec, "event": "write"})


def load_pointer(info):
    for s in pointer_slugs(info):
        f = LATEST / f"{s}.json"
        if f.is_file():
            try:
                return f, json.loads(f.read_text())
            except Exception:
                continue
    return None, None


def sid_pointer_file(sid8):
    return LATEST / f"sid-{sid8}.json"


def resolve_sid(explicit=None):
    """--sid, else CLAUDE_SESSION_ID / CLAUDE_CODE_SESSION_ID, else session_key.sh. '' when unknown."""
    sid = explicit or os.environ.get("CLAUDE_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") \
        or session().get("sid", "")
    return "" if not sid or sid.startswith("unknown") else sid


def load_json(f):
    try:
        return json.loads(Path(f).read_text())
    except Exception:
        return None


def folder_live_threads(info):
    """Live (status exactly 'live') threads whose handoff cwd or git_root is this folder (or its canonical repo)."""
    here = {info["cwd"]} | ({info["canonical"]} if info["canonical"] else set())
    out = []
    for h, fm in handoffs():
        if fm.get("status", "live") != "live":
            continue
        if here & {x for x in (fm.get("cwd", ""), fm.get("git_root", "")) if x}:
            out.append((h, fm))
    return out


def find_pointer(info, sid=None, name=None):
    """(kind, file, pointer, extra): kind in name|sid|cwd|ambiguous|none."""
    if name:
        n = name.lower()
        for h, fm in handoffs():
            if fm.get("status", "live") == "live" and (n in h.parent.name.lower() or n in fm.get("description", "").lower()):
                return "name", h, {"thread": h.parent.name, "handoff": str(h), "status": "active",
                                   "resume_one_liner": fm.get("description", "")}, None
    sid = resolve_sid(sid)
    if sid:
        f = sid_pointer_file(sid[:8])
        p = load_json(f) if f.is_file() else None
        if p:
            return "sid", f, p, None
    live = folder_live_threads(info)
    if len(live) >= 2:
        return "ambiguous", None, None, [h.parent.name for h, _ in live]
    f, p = load_pointer(info)
    return ("cwd", f, p, None) if p else ("none", None, None, None)


def cmd_show(a):
    kind, f, p, threads = find_pointer(repo_info(a.cwd), a.sid, a.name)
    if kind == "ambiguous":
        if a.json:
            print(json.dumps({"ambiguous": True, "threads": threads}, indent=1))
        else:
            print("Several live threads in this folder:\n" + "\n".join(threads))
        sys.exit(2)
    if not p:
        print("no pointer for this cwd" if not a.json else "{}")
        sys.exit(1)
    print(json.dumps({"file": str(f), "via": kind, **p}, indent=1) if a.json else
          f"{f}\nthread {p.get('thread')} · {p.get('status')} · written {p.get('written')} · via {kind}\n"
          f"{p.get('resume_one_liner', '')}")


def handoffs():
    for h in sorted(THREADS.glob("*/handoff.md")):
        try:
            fm, _, _ = read_fm(h)
        except Exception:
            continue
        yield h, fm


def cmd_candidates(a):
    info = repo_info(a.cwd)
    me_sid = a.sid or session().get("sid", "")
    out, seen = [], set()

    def add(h, fm, why):
        if str(h) in seen:
            return
        seen.add(str(h))
        out.append({"thread": h.parent.name, "handoff": str(h), "why": why, "status": fm.get("status", ""),
                    "updated": fm.get("updated", ""), "branch": fm.get("branch", ""),
                    "description": fm.get("description", "")})

    live = [(h, fm) for h, fm in handoffs() if not fm.get("status", "live").startswith(("superseded", "done"))]
    if a.name:
        n = a.name.lower()
        for h, fm in live:
            if n in h.parent.name.lower() or n in fm.get("description", "").lower():
                add(h, fm, "name")
    if me_sid:
        sp = load_json(sid_pointer_file(me_sid[:8])) if sid_pointer_file(me_sid[:8]).is_file() else None
        if sp and sp.get("status") == "active" and Path(sp.get("handoff", "")).is_file():
            add(Path(sp["handoff"]), read_fm(sp["handoff"])[0], "session-pointer")
    folder_live = folder_live_threads(info)
    if len(folder_live) < 2:
        f, p = load_pointer(info)
        if p and p.get("status") == "active" and Path(p.get("handoff", "")).is_file():
            add(Path(p["handoff"]), read_fm(p["handoff"])[0], "pointer")
    for h, fm in folder_live if len(folder_live) >= 2 else []:
        add(h, fm, "folder-live")
    for h, fm in live:
        if me_sid and fm.get("session_id") == me_sid:
            add(h, fm, "same-session")
    same_repo = [(h, fm) for h, fm in live if h.parent.name.startswith(info["repo_id"] + "--")]
    for h, fm in same_repo:
        if info["branch"] and fm.get("branch") == info["branch"]:
            add(h, fm, "same-repo+branch")
    for h, fm in sorted(same_repo, key=lambda x: x[1].get("updated", ""), reverse=True):
        add(h, fm, "open-in-repo")
    if a.json:
        print(json.dumps(out, indent=1))
    else:
        for i, c in enumerate(out, 1):
            print(f"{i}. [{c['why']}] {c['thread']} · {c['status']} · {c['updated'][:16]} · {c['description'][:90]}")
        if not out:
            print("no candidates")


def cmd_mark_resumed(a):
    info = repo_info(a.cwd)
    with locked(str(LOCK)):
        f, p = load_pointer(info)
        sp = load_json(sid_pointer_file(a.by)) if sid_pointer_file(a.by).is_file() else None
        thread = a.thread or (sp or {}).get("thread") or (p or {}).get("thread")
        if not thread:
            sys.exit("no pointer and no --thread")
        files = [LATEST / f"{s}.json" for s in pointer_slugs(info)] + sorted(LATEST.glob("sid-*.json"))
        for pf in files:
            if pf.is_file():
                d = json.loads(pf.read_text())
                if d.get("thread") == thread:
                    d.update(status="resumed", resumed_by=a.by, resumed_at=now_iso())
                    write_atomic(pf, json.dumps(d, indent=1, ensure_ascii=False) + "\n")
                    print(f"pointer resumed: {pf}")
        h = THREADS / thread / "handoff.md"
        if h.is_file():
            set_fm(h, status=f"resumed-by {a.by}")
            print(f"handoff status: resumed-by {a.by}")
        append_index({"event": "resumed", "thread": thread, "by": a.by, "cwd": info["cwd"], "written": now_iso()})


def cmd_supersede(a):
    tdir = THREADS / a.thread
    if not tdir.is_dir():
        print("new thread, nothing to supersede")
        return
    with locked(str(LOCK)):
        h = tdir / "handoff.md"
        if h.is_file():
            fm, _, _ = read_fm(h)
            old_sid8 = fm.get("session_id", "")[:8]
            if old_sid8 and old_sid8 != a.by and not fm.get("status", "").startswith(("superseded", "done")):
                dst = tdir / "history" / f"{time.strftime('%Y-%m-%dT%H%M%S')}_{old_sid8}.md"
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(h, dst)
                set_fm(dst, status="superseded", superseded_by=a.by)
                print(f"kept older handoff: {dst}")
        for o in tdir.glob("handoff.*.md"):
            fm, _, _ = read_fm(o)
            if not fm.get("status", "").startswith(("superseded", "done")):
                set_fm(o, status="superseded", superseded_by=a.by)
                print(f"superseded: {o}")
        for pf in LATEST.glob("*.json") if LATEST.is_dir() else []:
            d = json.loads(pf.read_text())
            if d.get("thread") == a.thread and d.get("status") == "active" and d.get("session_id", "")[:8] != a.by:
                d.update(status="superseded", superseded_by=a.by)
                write_atomic(pf, json.dumps(d, indent=1, ensure_ascii=False) + "\n")
                print(f"pointer superseded: {pf}")


def cmd_log(a):
    me = session()
    text = Path(a.file).read_text(encoding="utf-8") if a.file else sys.stdin.read()
    f = THREADS / a.thread / "log" / f"{time.strftime('%Y-%m-%dT%H%M%S')}_{me.get('sid8', 'unknown')}.md"
    if f.exists():
        f = f.with_name(f.stem + f"_{os.getpid()}.md")
    write_atomic(f, text if text.endswith("\n") else text + "\n")
    print(f)


def cmd_set_fm(a):
    kv = {}
    for item in a.pairs:
        k, _, v = item.partition("=")
        kv[k] = v
    set_fm(a.file, **kv)
    print(f"updated {a.file}: {', '.join(kv)}")


def archive_one(h, thread, status, dry=False):
    dst = BRAIN / "archive" / time.strftime("%Y-%m") / f"{thread}--handoff.md"
    if dst.exists():
        dst = dst.with_name(f"{thread}--handoff-{time.strftime('%Y%m%dT%H%M%S')}.md")
    if dry:
        print(f"would archive {h} -> {dst}")
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(h), dst)
    set_fm(dst, status=status, updated=now_iso())
    stub = h.with_name("handoff.md")
    if not stub.exists():
        write_atomic(stub, f"---\nname: {thread}\nstatus: {status}\nupdated: {now_iso()}\nsuperseded_by: {dst}\n---\n"
                           f"Archived: {dst}\n")
    print(f"archived {h} -> {dst}")
    return dst


def cmd_archive(a):
    h = THREADS / a.thread / "handoff.md"
    if not h.is_file():
        sys.exit(f"no handoff: {h}")
    with locked(str(LOCK)):
        archive_one(h, a.thread, a.status)
        for pf in LATEST.glob("*.json") if LATEST.is_dir() else []:
            d = json.loads(pf.read_text())
            if d.get("thread") == a.thread and d.get("status") == "active":
                d.update(status=a.status)
                write_atomic(pf, json.dumps(d, indent=1, ensure_ascii=False) + "\n")


def cmd_condense(a):
    me = session()
    since = datetime.fromisoformat(a.since).timestamp() if a.since else None
    cutoff = time.time() - a.days * 86400
    with locked(str(LOCK)):
        for h, fm in list(handoffs()):
            if fm.get("status") not in ("done", "closed"):
                continue
            mt = h.stat().st_mtime
            other = fm.get("session_id") and fm.get("session_id") != me.get("sid")
            if other and (time.time() - mt < 7200 or (since and mt > since)):
                print(f"skip (touched recently by another session): {h}")
                continue
            if mt < cutoff:
                archive_one(h, h.parent.name, fm.get("status"), a.dry_run)


def stale_threads(days):
    """Open threads (status not done/closed/archived) whose newest file is older than `days`.
    condense only archives status=done, so abandoned live threads piled up."""
    cutoff = time.time() - days * 86400
    out = []
    for h, fm in handoffs():
        if str(fm.get("status", "")).split(" ")[0] in ("done", "closed", "archived", "superseded"):
            continue
        newest = max((p.stat().st_mtime for p in h.parent.rglob("*") if p.is_file()), default=h.stat().st_mtime)
        if newest < cutoff:
            out.append((h.parent.name, time.strftime("%Y-%m-%d", time.localtime(newest))))
    return out


def cmd_stale(a):
    rows = stale_threads(a.days)
    for name, day in rows:
        print(f"{name}\t{day}")
    print(f"{len(rows)} open threads untouched for {a.days}+ days: distil to archive/<YYYY-MM>/thread-digests/, "
          f"then `archive --thread <id> --status archived`", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("thread-id"); p.add_argument("--topic", required=True); p.add_argument("--cwd", default=os.getcwd())
    p = sp.add_parser("scaffold"); p.add_argument("--topic", required=True); p.add_argument("--cwd", default=os.getcwd())
    p = sp.add_parser("write")
    p.add_argument("--thread", required=True); p.add_argument("--summary", required=True)
    p.add_argument("--resume", required=True); p.add_argument("--handoff"); p.add_argument("--cwd", default=os.getcwd())
    p.add_argument("--sid")
    p = sp.add_parser("show"); p.add_argument("--cwd", default=os.getcwd()); p.add_argument("--json", action="store_true")
    p.add_argument("--sid"); p.add_argument("--name")
    p = sp.add_parser("candidates")
    p.add_argument("--name"); p.add_argument("--sid"); p.add_argument("--cwd", default=os.getcwd()); p.add_argument("--json", action="store_true")
    p = sp.add_parser("mark-resumed"); p.add_argument("--by", required=True); p.add_argument("--thread"); p.add_argument("--cwd", default=os.getcwd())
    p = sp.add_parser("supersede"); p.add_argument("--thread", required=True); p.add_argument("--by", required=True)
    p = sp.add_parser("log"); p.add_argument("--thread", required=True); p.add_argument("--file")
    p = sp.add_parser("set-fm"); p.add_argument("file"); p.add_argument("pairs", nargs="+")
    p = sp.add_parser("archive"); p.add_argument("--thread", required=True); p.add_argument("--status", default="done")
    p = sp.add_parser("condense")
    p.add_argument("--days", type=int, default=7); p.add_argument("--since"); p.add_argument("--dry-run", action="store_true")
    p = sp.add_parser("stale"); p.add_argument("--days", type=int, default=14)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd.replace("-", "_")](a)


if __name__ == "__main__":
    main()
