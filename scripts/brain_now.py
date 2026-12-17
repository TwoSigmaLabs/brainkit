#!/usr/bin/env python3
"""Edit <brain>/now.md one keyed line at a time (safe with concurrent sessions).

  brain_now.py upsert --id <repo>--<topic> --title T --state S --next N [--date D] [--handoff PATH]
  brain_now.py close --id <repo>--<topic>
  brain_now.py list [--json]

Line format: - <!-- t:<id> --> **Title** — state; next: … → threads/<id>/handoff.md (date)
Only the keyed line changes; every other line (header, legacy bullets) is kept as is.
Cap: [brain].max_threads lines (default 30); a new id beyond that exits 2 and prints the list.
Brain folder from brainkit.toml; env BRAIN_DIR overrides it (tests).
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from withlock import locked  # noqa: E402
from brainkit_config import brain_path, cfg  # noqa: E402

BRAIN = brain_path()
NOW = BRAIN / "now.md"
CLOSED = BRAIN / "archive" / "now-closed.md"
LOCK = BRAIN / ".locks" / "now.lock"
CAP = int(cfg()["brain"].get("max_threads", 30))
HEADER = [
    "# now — open threads",
    "_One line per live thread. Edit only via brain_now.py; closed lines go to archive/now-closed.md._",
]
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*--[A-Za-z0-9][A-Za-z0-9._-]*$")
KEY_RE = re.compile(r"^- <!-- t:(\S+) -->")
LINE_RE = re.compile(
    r"^- <!-- t:(?P<id>\S+) --> \*\*(?P<title>.*?)\*\* — (?P<state>.*?); next: (?P<next>.*?)"
    r" → (?P<handoff>\S+) \((?P<date>[^)]*)\)\s*$")


def read_lines():
    return NOW.read_text(encoding="utf-8").splitlines() if NOW.exists() else list(HEADER) + [""]


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def thread_lines(lines):
    return [ln for ln in lines if ln.startswith("- ")]


def parse(line):
    m = LINE_RE.match(line)
    if m:
        return m.groupdict()
    k = KEY_RE.match(line)
    return {"id": k.group(1) if k else None, "raw": line}


def one_line(s):
    return " ".join(str(s).split())


def cmd_upsert(a):
    if not ID_RE.match(a.id):
        sys.exit(f"bad --id {a.id!r}: want <repo>--<topic>")
    handoff = a.handoff or f"threads/{a.id}/handoff.md"
    new = (f"- <!-- t:{a.id} --> **{one_line(a.title)}** — {one_line(a.state)}; "
           f"next: {one_line(a.next)} → {handoff} ({a.date or time.strftime('%Y-%m-%d')})")
    with locked(str(LOCK)):
        lines = read_lines()  # re-read under the lock, right before writing
        idx = [i for i, ln in enumerate(lines) if (KEY_RE.match(ln) or [None, None])[1] == a.id]
        if idx:
            lines[idx[0]] = new
            for i in reversed(idx[1:]):  # drop accidental duplicates of the same key
                del lines[i]
        else:
            if len(thread_lines(lines)) >= CAP:
                print(f"now.md is full ({CAP} threads); close one first:", file=sys.stderr)
                print("\n".join(thread_lines(lines)))
                return 2
            last = max([i for i, ln in enumerate(lines) if ln.startswith("- ")], default=None)
            if last is None:
                while lines and not lines[-1].strip():
                    lines.pop()
                lines += ["", new]
            else:
                lines.insert(last + 1, new)
        write_atomic(NOW, "\n".join(lines).rstrip("\n") + "\n")
    print(("updated " if idx else "added ") + a.id)
    return 0


def cmd_close(a):
    with locked(str(LOCK)):
        lines = read_lines()
        hit = [ln for ln in lines if (KEY_RE.match(ln) or [None, None])[1] == a.id]
        if not hit:
            print(f"no open thread {a.id}", file=sys.stderr)
            return 1
        keep = [ln for ln in lines if ln not in hit]
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        old = CLOSED.read_text(encoding="utf-8") if CLOSED.exists() else "# now.md closed threads\n\n"
        write_atomic(CLOSED, old.rstrip("\n") + "\n" + "".join(f"{stamp} {h}\n" for h in hit))
        write_atomic(NOW, "\n".join(keep).rstrip("\n") + "\n")
    print(f"closed {a.id}")
    return 0


def cmd_list(a):
    rows = [parse(ln) for ln in thread_lines(read_lines())]
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        for r in rows:
            print(f"{r.get('id') or '(unkeyed)'}\t{r.get('title') or r.get('raw')}")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("upsert")
    u.add_argument("--id", required=True)
    u.add_argument("--title", required=True)
    u.add_argument("--state", required=True)
    u.add_argument("--next", required=True)
    u.add_argument("--date")
    u.add_argument("--handoff")
    c = sub.add_parser("close")
    c.add_argument("--id", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--json", action="store_true")
    a = p.parse_args()
    try:
        return {"upsert": cmd_upsert, "close": cmd_close, "list": cmd_list}[a.cmd](a)
    except TimeoutError as e:
        print(f"brain_now: {e}", file=sys.stderr)
        return 75


if __name__ == "__main__":
    sys.exit(main())
