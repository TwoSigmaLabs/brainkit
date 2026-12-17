#!/bin/bash
# verify_anchors.sh <handoff.md> [--offline]
# Resolves every anchor in a handoff before a skill may say "saved":
#   repo#N / owner/repo#N / alias#N ([git].repo_aliases) / bare #N (frontmatter repo|git_root)
#                                   → gh api repos/<o>/<r>/issues/<N>   (PRs are issues too)
#   owner/repo@SHA                  → gh api repos/<o>/<r>/commits/<sha> (remote; no fetch needed)
#   7–40 hex SHA (has a digit and a letter) → git cat-file -e in the line's repo, then
#                                             frontmatter git_root, then every hub checkout
#   wf_* run id                     → ~/.claude/projects/*/*/**/workflows/wf_*/journal.jsonl or wf_*.json
#   absolute path (/…, ~/…)         → test -e   (globs and <placeholders> are skipped)
#   URL                             → shape only (scheme + host)
# Lines containing "unverified" or "noverify" are reported SKIP and never fail; the frontmatter
# aliases: line is ignored; "<[tracker].id_prefix> #N" is SKIP (not GitHub); 8-hex Claude
# session ids are OK. Repos/hub/aliases come from brainkit.toml.
# Prints OK / MISSING / SKIP / ERROR per anchor. Exit 0 all good, 1 any MISSING, 3 only ERRORs
# (gh/network unavailable). --offline skips gh lookups (reported SKIP).
set -euo pipefail
[ $# -ge 1 ] || { echo "usage: verify_anchors.sh <handoff.md> [--offline]" >&2; exit 2; }
HERE="$(cd "$(dirname "$(python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "${BASH_SOURCE[0]}")")" && pwd)"
exec python3 - "$HERE" "$@" <<'PY'
import json, os, pathlib, re, subprocess, sys
from urllib.parse import urlparse

here, path = sys.argv[1], sys.argv[2]
offline = "--offline" in sys.argv[3:]
sys.path.insert(0, os.path.join(here, "..", "lib"))
from brainkit_config import cfg, hub_path, brain_path
HUB = hub_path()
CH = pathlib.Path(os.environ.get("CLAUDE_HOME") or pathlib.Path.home() / ".claude")
text = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")
ALIAS = {**{str(k): str(v) for k, v in (cfg()["git"].get("repo_aliases") or {}).items()},
         "PR": None, "Issue": None, "issue": None}
TRACKER_PREFIX = str(cfg()["tracker"].get("id_prefix") or "").lower()
SPACED = [str(p) for p in (HUB, brain_path(), pathlib.Path.home()) if p and " " in str(p)]


def run(cmd, t=20, cwd=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=t, cwd=cwd)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as e:
        return 99, "", str(e)


def nwo_of(d):
    rc, url, _ = run(["git", "-C", str(d), "remote", "get-url", "origin"], 5)
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(\.git)?$", url)
    return m.group(1) if m else ""


# frontmatter
fm = {}
m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
if m:
    for ln in m.group(1).splitlines():
        if ":" in ln:
            k, v = ln.split(":", 1)
            fm[k.strip()] = v.strip().strip("'\"")
git_root = fm.get("git_root") or fm.get("cwd") or ""
fm_nwo = fm.get("repo") if "/" in fm.get("repo", "") else ""
if not fm_nwo and git_root and pathlib.Path(git_root).is_dir():
    fm_nwo = nwo_of(git_root)

# HUB checkouts: name -> path, nwo; canonical ones first (skip *-wt, they share objects)
repos = {}
for d in sorted(HUB.iterdir()) if HUB and HUB.is_dir() else []:
    if d.is_dir() and (d / ".git").exists() and not d.name.endswith("-wt"):
        repos[d.name] = d
_rc, _top, _ = run(["git", "rev-parse", "--show-toplevel"], 5)
if _rc == 0 and _top and pathlib.Path(_top).name not in repos:
    repos[pathlib.Path(_top).name] = pathlib.Path(_top)
name2nwo = {}


def resolve_name(name):
    if "/" in name:
        return name
    if name in ALIAS:
        return ALIAS[name] or fm_nwo
    for n, d in repos.items():
        if n.lower() == name.lower():
            if n not in name2nwo:
                name2nwo[n] = nwo_of(d)
            return name2nwo[n]
    return ""


results = []  # (status, kind, anchor, detail)
seen = set()


def rec(status, kind, anchor, detail=""):
    if (kind, anchor) in seen:
        return
    seen.add((kind, anchor))
    results.append((status, kind, anchor, detail))


gh_cache = {}


def check_issue(nwo, num):
    key = f"{nwo}#{num}"
    if key in gh_cache:
        return gh_cache[key]
    if offline:
        r = ("SKIP", "offline")
    else:
        rc, out, err = run(["gh", "api", f"repos/{nwo}/issues/{num}", "--jq", "[.state, (.pull_request != null), .title] | @tsv"], 25)
        if rc == 0:
            st, ispr, title = (out.split("\t") + ["", "", ""])[:3]
            r = ("OK", f"{'PR' if ispr == 'true' else 'issue'} {st}: {title[:60]}")
        elif "Not Found" in err or "404" in err:
            r = ("MISSING", "gh: not found")
        else:
            r = ("ERROR", "gh: " + (err.splitlines() or ["error"])[-1][:100])
    gh_cache[key] = r
    return r


sha_cache = {}


def check_sha(sha, prefer):
    order = [p for p in prefer if p] + [str(d) for d in repos.values()]
    for d in dict.fromkeys(order):
        if not pathlib.Path(d).is_dir():
            continue
        if (d, sha) not in sha_cache:
            sha_cache[(d, sha)] = run(["git", "-C", d, "cat-file", "-e", f"{sha}^{{commit}}"], 5)[0] == 0
        if sha_cache[(d, sha)]:
            return "OK", f"in {pathlib.Path(d).name}"
    return "MISSING", "no checkout has this commit (fetch? wrong repo?)"


def check_wf(run_id):
    hits = list(CH.glob(f"projects/*/*/**/workflows/{run_id}/journal.jsonl")) + list(CH.glob(f"projects/*/*/workflows/{run_id}.json"))
    return ("OK", str(hits[0])) if hits else ("MISSING", "no journal/state under ~/.claude/projects")


UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
WF = re.compile(r"\bwf_[0-9a-f]{8}-[0-9a-z]{3}\b")
URL = re.compile(r"https?://[^\s`'\"<>)\]|]+")
ISSUE = re.compile(r"(?<![\w/.-])((?:[A-Za-z0-9][\w.-]*/)?[A-Za-z][\w.-]*)?#(\d{1,7})\b")
SHA = re.compile(r"(?<![\w/.-])[0-9a-f]{7,40}(?![\w-])")
PATH = re.compile(r"(?:(?<=[\s`'\"(=])|^)((?:~|/Users|/home|/private|/tmp|/opt|/var|/etc|/srv|/mnt)/[^\s`'\"|,;)\]]*)")

for ln in text.splitlines():
    if ln.startswith("aliases:"):
        continue  # search aliases, not anchors
    skip = re.search(r"unverified|noverify", ln, re.I)
    work = ln
    for sp in SPACED:  # keep configured paths with spaces as one token
        work = work.replace(sp, sp.replace(" ", "\x00"))
    for u in URL.findall(work):
        u = u.replace("\x00", " ").rstrip(".,:;")
        p = urlparse(u)
        rec("SKIP" if skip else ("OK" if p.scheme and p.netloc and "." in p.netloc else "MISSING"), "url", u, "shape only")
    work_nourl = URL.sub(" ", work)
    for w in WF.findall(work_nourl):
        rec("SKIP", "wf", w, "line marked unverified") if skip else rec(*(lambda r: (r[0], "wf", w, r[1]))(check_wf(w)))
    scrub = UUID.sub(" ", WF.sub(" ", work_nourl))
    for p in PATH.findall(scrub):
        p = p.replace("\x00", " ").rstrip(".:,")
        if re.search(r"[*?<>{}$]|\.\.\.|…", p):
            rec("SKIP", "path", p, "glob/placeholder")
            continue
        full = os.path.expanduser(p)
        rec("SKIP" if skip else ("OK" if os.path.exists(full) else "MISSING"), "path", p,
            "line marked unverified" if skip else "")
    line_repo = ""
    for tok in re.findall(r"[A-Za-z0-9][\w.-]*", scrub):
        if tok in repos:
            line_repo = str(repos[tok]); break
    for mm in ISSUE.finditer(scrub):
        name, num = mm.group(1), mm.group(2)
        prev = re.search(r"([A-Za-z][\w.-]*)\s+$", scrub[:mm.start()]) if not name else None
        if prev and TRACKER_PREFIX and prev.group(1).lower() == TRACKER_PREFIX:
            rec("SKIP", "tracker", f"{prev.group(1)} #{num}", "tracker id, not a GitHub number")
            continue
        if prev and (prev.group(1) in ALIAS and ALIAS[prev.group(1)] or prev.group(1) in repos):
            name = prev.group(1)
        nwo = resolve_name(name) if name else fm_nwo
        label = f"{name}#{num}" if name else f"#{num} ({nwo or 'no repo'})"
        if not nwo:
            rec("SKIP" if skip else "MISSING", "issue", label, "no repo for this number (write owner/repo#N)")
            continue
        if skip:
            rec("SKIP", "issue", label, "line marked unverified")
            continue
        st, det = check_issue(nwo, num)
        rec(st, "issue", label, f"{nwo}: {det}")
    for o_r, s in re.findall(r"\b([A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*)@([0-9a-f]{7,40})\b", scrub):
        if skip or offline:
            rec("SKIP", "sha", f"{o_r}@{s}", "unverified line" if skip else "offline")
            continue
        rc, out, err = run(["gh", "api", f"repos/{o_r}/commits/{s}", "--jq", ".sha"], 25)
        rec("OK" if rc == 0 else ("MISSING" if "404" in err or "No commit" in err or "Not Found" in err else "ERROR"),
            "sha", f"{o_r}@{s}", "gh api (remote)" if rc == 0 else (err.splitlines() or ["error"])[-1][:80])
    scrub = re.sub(r"\b[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*@[0-9a-f]{7,40}\b", " ", scrub)
    for s in SHA.findall(scrub):
        if not (re.search(r"[0-9]", s) and re.search(r"[a-f]", s)):
            continue
        if skip:
            rec("SKIP", "sha", s, "line marked unverified")
            continue
        if len(s) == 8 and (list(CH.glob(f"projects/*/{s}-*")) or list(CH.glob(f"cockpit/{s}-*.json"))):
            rec("OK", "sid", s, "Claude session id")
            continue
        st, det = check_sha(s, [line_repo, git_root])
        rec(st, "sha", s, det)

w = max([len(r[2]) for r in results] + [10])
for st, kind, anc, det in results:
    print(f"{st:<7} {kind:<5} {anc:<{min(w, 70)}}  {det}")
cnt = {k: sum(1 for r in results if r[0] == k) for k in ("OK", "MISSING", "SKIP", "ERROR")}
print(f"-- {len(results)} anchors: " + ", ".join(f"{v} {k}" for k, v in cnt.items()))
sys.exit(1 if cnt["MISSING"] else 3 if cnt["ERROR"] else 0)
PY
