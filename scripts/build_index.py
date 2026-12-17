#!/usr/bin/env python3
"""Regenerate <brain>/INDEX.md (repo/worktree/folder/doc map of [brain].hub + Brain section;
only when a hub is configured) and the <!-- brain:begin -->…<!-- brain:end --> block in every
~/.claude/projects/*/memory/MEMORY.md that already contains one (add the two marker lines to a
MEMORY.md to opt in). Writes only when content changed (tmp+rename). Link check reports, never
fails.  Flags: --dry-run (print what would change, write nothing).
Paths come from brainkit.toml; env overrides (tests): HUB_DIR, BRAIN_DIR, CLAUDE_PROJECTS_DIR.
"""
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from brainkit_config import brain_path, hub_path  # noqa: E402

BRAIN = brain_path()
HUB = hub_path()  # None = no repo map
ROOT = HUB or BRAIN
PROJECTS = Path(os.environ.get("CLAUDE_PROJECTS_DIR") or Path.home() / ".claude" / "projects")
SKIP = {".git", ".venv", ".DS_Store", ".playwright-mcp", ".obsidian"}
CLOSED = {"closed", "done", "superseded", "archived", "abandoned"}
BEGIN, END = "<!-- brain:begin -->", "<!-- brain:end -->"
FIXED = (f'Long-term memory: {BRAIN}. Do not load it; look it up. Map: now.md (open work) · '
         'threads/<repo>--<topic>/handoff.md (resume points) · facts/ · projects/ · feedback.md · archive/ · INDEX.md. '
         'Look up first: brainkit memq "<query>" (then `brainkit memq show <path>`).')
DRY = "--dry-run" in sys.argv


def git(*args, cwd):
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def remote(d: Path) -> str:
    return git("remote", "get-url", "origin", cwd=d)


def canonical_repo(d):
    """Worktrees and the main checkout map to the same main-checkout path."""
    if not d or not Path(d).is_dir():
        return None
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=d)
    if not common:
        return None
    p = Path(common)
    return str(p.parent if p.name == ".git" else p)


def frontmatter(path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return {}, ""
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    fm = {}
    if m:
        for line in m.group(1).splitlines():
            if ":" in line and not line.startswith((" ", "\t", "-")):
                k, v = line.split(":", 1)
                fm[k.strip()] = v.strip().strip("\"'")
    return fm, text


def write_if_changed(path: Path, text: str, ignore_first_line=False) -> bool:
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old is not None:
        a, b = (old.split("\n", 1)[-1], text.split("\n", 1)[-1]) if ignore_first_line else (old, text)
        if a == b:
            return False
    if DRY:
        print(f"[dry-run] would write {path} ({len(text)} bytes)")
        return True
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return True


# ---------------------------------------------------------------- threads
def load_threads():
    out = []
    for h in sorted(BRAIN.glob("threads/*/handoff.md")):
        fm, _ = frontmatter(h)
        tid = h.parent.name
        upd = fm.get("updated") or date.fromtimestamp(h.stat().st_mtime).isoformat()
        out.append({
            "id": tid, "path": h, "repo": fm.get("repo", ""), "cwd": fm.get("cwd", ""),
            "git_root": fm.get("git_root", ""), "branch": fm.get("branch", ""),
            "status": (fm.get("status") or "open").lower(), "updated": upd[:10],
            "title": fm.get("title") or fm.get("name") or fm.get("description", "")[:80] or tid,
        })
    for t in out:
        t["canon"] = canonical_repo(t["git_root"]) or canonical_repo(t["cwd"])
    return out


def _memory_rows():
    """One line per long-term note (facts/ and projects/): the index a session reads instead of the notes."""
    rows = []
    for folder in ("facts", "projects"):
        for f in sorted((BRAIN / folder).glob("*.md")):
            fm = frontmatter(f)[0]
            d = " ".join(str(fm.get("description", "")).split())
            d = (d[:150] + "…") if len(d) > 150 else d
            rows.append(f"| {folder}/{f.name} | {d or '-'} | {str(fm.get('updated', ''))[:10] or '-'} |")
    return rows


def brain_section(threads):
    def n(pattern):
        return sum(1 for _ in BRAIN.glob(pattern))
    live = [t for t in threads if t["status"] not in CLOSED]
    rows = [f"| {t['id']} | {t['repo'] or '-'} | {t['branch'] or '-'} | {t['status']} | {t['updated']} |"
            for t in sorted(live, key=lambda t: t["updated"], reverse=True)]
    return [
        "## Brain",
        f"facts: {n('facts/*.md')} · projects: {n('projects/*.md')} · archive: {n('archive/**/*.md')} · "
        f"threads: {len(threads)} ({len(live)} open) · search: `brainkit memq \"<query>\"`",
        "",
        "### Long-term memory: look up, do not load",
        "Search first (`brainkit memq`), then read only the file you need. Finished work lives in `archive/` (same search).",
        "",
        "| file | what it holds | updated |", "|---|---|---|", *_memory_rows(), "",
        f"### Live threads ({len(live)})",
        "| thread | repo | branch | status | updated |", "|---|---|---|---|---|", *rows, "",
    ]


# ---------------------------------------------------------------- MEMORY.md brain blocks
def slug_to_cwd(slug):
    """Claude project slug = path with every non-alphanumeric char turned into '-'. Walk the fs."""
    def walk(d, rest):
        if not rest:
            return d
        try:
            kids = sorted(os.scandir(d), key=lambda e: e.name)
        except OSError:
            return None
        for e in kids:
            if not e.is_dir(follow_symlinks=False):
                continue
            enc = "-" + re.sub(r"[^A-Za-z0-9]", "-", e.name)
            if rest == enc or rest.startswith(enc + "-"):
                hit = walk(e.path, rest[len(enc):])
                if hit:
                    return hit
        return None
    return walk("/", slug) if slug.startswith("-") else None


def _open_lines(mine, keep=8):
    """MEMORY.md is loaded every session: list only the newest few open threads, the rest by lookup."""
    if not mine:
        return ["Open threads for this repo: none."]
    # mine lines end with '(status, YYYY-MM-DD) → path'; newest first
    def day(l):
        m = re.search(r"\(([^,()]*), (\d{4}-\d\d-\d\d)\)", l)
        return m.group(2) if m else ""
    mine = sorted(mine, key=day, reverse=True)
    out = [f"Open threads for this repo: {len(mine)} (newest {min(keep, len(mine))} below; all: now.md or brainkit memq --status live):"]
    out += mine[:keep]
    return out


def brain_block(threads, cwd):
    canon = canonical_repo(cwd)
    mine = []
    for t in threads:
        if t["status"] in CLOSED:
            continue
        if canon:
            ok = t["canon"] == canon or (t["repo"] and t["repo"] == Path(canon).name)
        else:
            ok = t["cwd"] and os.path.normpath(t["cwd"]) == os.path.normpath(cwd)
        if ok:
            mine.append(f"- {t['id']} — {t['title']} ({t['status']}, {t['updated']}) → {t['path']}")
    return "\n".join([BEGIN, FIXED, *_open_lines(mine), END])


def update_memory_blocks(threads):
    changed = skipped = 0
    for mem in sorted(PROJECTS.glob("*/memory/MEMORY.md")):
        text = mem.read_text(encoding="utf-8", errors="replace")
        if BEGIN not in text or END not in text:
            continue
        cwd = slug_to_cwd(mem.parent.parent.name)
        if not cwd:
            skipped += 1  # repo dir gone: leave the block as it is
            continue
        new = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END), lambda _: brain_block(threads, cwd),
                     text, count=1, flags=re.S)
        changed += write_if_changed(mem, new)
    return changed, skipped


# ---------------------------------------------------------------- link check
def link_check(threads):
    broken = []
    files = [BRAIN / "now.md", *(t["path"] for t in threads)]
    for f in files:
        if not f.exists():
            continue
        text = re.sub(r"```.*?```", "", f.read_text(encoding="utf-8", errors="replace"), flags=re.S)
        targets = re.findall(r"→ `?([\w./-]+\.md)`?", text) + re.findall(r"\]\(([^)\s#]+)", text)
        for tgt in targets:
            if re.match(r"[a-z]+:", tgt):
                continue
            p = Path(tgt) if tgt.startswith("/") else None
            cands = [p] if p else [f.parent / tgt, BRAIN / tgt, ROOT / tgt]
            if not any(c.exists() for c in cands):
                broken.append(f"{f.relative_to(BRAIN)} → {tgt}")
    return broken


def main() -> None:
    repos, worktrees, folders, docs = [], [], [], []
    for p in sorted(HUB.iterdir() if HUB and HUB.is_dir() else [], key=lambda x: x.name.lower()):
        if p.name in SKIP or p.name.startswith(".") and p.name not in (".planning", ".claude"):
            continue
        if p.is_dir():
            git_p = p / ".git"
            has_ctx = "✅" if (p / "CLAUDE.md").exists() else "❌"
            if git_p.is_file():  # worktree: .git is a pointer file
                worktrees.append(f"| {p.name} | {has_ctx} |")
            elif git_p.is_dir():
                repos.append(f"| {p.name} | {has_ctx} | {remote(p) or '(no remote)'} |")
            else:
                folders.append(f"| {p.name} | {has_ctx} |")
        elif p.suffix.lower() in (".md", ".pdf"):
            docs.append(f"- [[{p.name}]]" if p.suffix == ".md" else f"- {p.name}")

    threads = load_threads()
    out = BRAIN / "INDEX.md"
    wrote = False if not HUB else write_if_changed(out, "\n".join([
        f"# INDEX — auto-generated {date.today()} by brainkit build_index.py. Do not hand-edit.",
        "",
        *brain_section(threads),
        f"## Git repos ({len(repos)})",
        "| repo | CLAUDE.md | remote |", "|---|---|---|", *repos, "",
        f"## Worktrees ({len(worktrees)})",
        "| worktree | CLAUDE.md |", "|---|---|", *worktrees, "",
        f"## Plain folders ({len(folders)})",
        "| folder | CLAUDE.md |", "|---|---|", *folders, "",
        f"## Loose docs at root ({len(docs)})", *docs, "",
    ]) + "\n", ignore_first_line=True)
    mem_changed, mem_skipped = update_memory_blocks(threads)
    broken = link_check(threads)
    for b in broken[:10]:
        print(f"link: broken {b}")
    open_n = sum(t["status"] not in CLOSED for t in threads)
    state = "no hub configured" if not HUB else ("would write" if DRY else "written") if wrote else "unchanged"
    print(f"{'[dry-run] ' if DRY else ''}INDEX.md: {state}; {len(repos)} repos, "
          f"{len(worktrees)} worktrees, {len(folders)} folders, {len(docs)} docs; threads {open_n} open; "
          f"MEMORY.md blocks updated {mem_changed} (skipped {mem_skipped}); broken links {len(broken)}")


if __name__ == "__main__":
    main()
