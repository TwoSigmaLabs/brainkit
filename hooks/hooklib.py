#!/usr/bin/env python3
"""brainkit hook library (stdlib only, Python 3.9+).

Usage: python3 -I hooklib.py <hook> [args]   (hook JSON on stdin, except `notify` and `backup --prune`)

Hooks: bash commit gh worktree files artifact hookd notify late ctx milestone prompt size audit backup post-issue.
Every hook prints a hook JSON decision (or nothing) and exits 0. It never uses exit 2, so a broken hook
cannot wedge a session. Config comes from lib/brainkit_config.py when it exists, else from the built-in
loader below (same file, same defaults): $BRAINKIT_CONFIG or ~/.config/brainkit/brainkit.toml.
"""
import datetime, fnmatch, glob, gzip, json, os, re, shlex, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)  # kit root: hooks/ sits directly under it
HOME = os.path.expanduser("~")
BK_HOME = os.environ.get("BRAINKIT_HOME") or os.path.join(HOME, ".brainkit")
STATE = os.path.join(BK_HOME, "state")
LOGS = os.path.join(BK_HOME, "logs")
CLAUDE_HOME = os.environ.get("CLAUDE_HOME") or os.path.join(HOME, ".claude")

# ---------- config ----------
DEFAULTS = {
    "brain": {"path": "~/brain", "hub": "", "max_threads": 30},
    "git": {"protected_branches": ["main", "master", "develop", "release/*"], "allowed_owners": [],
            "require_issue_ref": False, "simplify_hint": False},
    "tracker": {"kind": "none", "mcp_name": ""},
    "board": {"enabled": False, "owner": "", "project": "", "project_id": "", "status_field": "",
              "default_option": "", "exempt_repos": []},
    "secrets": {"keychain_service": "brainkit"},
    "notify": {"desktop": True, "ntfy_keychain_account": "ntfy-topic", "ntfy_server": "https://ntfy.sh",
               "quiet_hours": ["23:00", "08:00"]},
    "context": {"warn_pct": 70, "critical_pct": 80},
    "codex": {"enabled": True},
    "index": {"include_claude_memory": True},
    "hooks": {"guard_bash": True, "guard_commit": True, "guard_gh": True, "guard_worktree": True,
              "guard_files": True, "size_guard": True, "milestone": True, "prompt_router": True,
              "ctx_guard": True, "artifact_capture": True, "post_issue": True,
              "audit_log": False, "backup_transcript": False,
              "milestone_commands": ["gh pr merge", "gcloud run services update-traffic"],
              "memory_max_bytes": 12288, "memory_max_lines": 150, "now_max_bytes": 6144},
}


def config_path():
    return os.path.expanduser(os.environ.get("BRAINKIT_CONFIG") or os.path.join(HOME, ".config", "brainkit", "brainkit.toml"))


def _scalar(v):
    v = v.strip()
    if v[:3] in ('"""', "'''"):
        return v[3:-3]
    if v[:1] == '"':
        return json.loads(v) if v.endswith('"') else v.strip('"')
    if v[:1] == "'":
        return v.strip("'")
    if v in ("true", "false"):
        return v == "true"
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def _strip_comment(line):
    q, out = None, []
    for i, ch in enumerate(line):
        if q:
            if ch == q and line[i - 1] != "\\":
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#":
            break
        out.append(ch)
    return "".join(out).strip()


def _value(text):
    text = text.strip()
    if text.startswith("["):
        items = re.findall(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'|[^,\[\]\s]+', text[1:-1])
        return [_scalar(i) for i in items]
    if text.startswith("{"):
        d = {}
        for m in re.finditer(r'([A-Za-z0-9_-]+)\s*=\s*("(?:[^"\\]|\\.)*"|\'[^\']*\'|[^,}]+)', text[1:-1]):
            d[m.group(1)] = _scalar(m.group(2))
        return d
    return _scalar(text)


def mini_toml(text):
    """Tiny TOML subset for Pythons without tomllib: tables, key = scalar | array | inline table."""
    data, cur, buf, key = {}, None, "", None
    cur = data
    for raw in text.splitlines():
        line = _strip_comment(raw)
        if key is not None:  # continuing a multi-line array
            buf += " " + line
            if buf.count("[") <= buf.count("]"):
                cur[key] = _value(buf); key = None
            continue
        if not line:
            continue
        m = re.match(r"^\[\[\s*([^\]]+?)\s*\]\]$", line)
        if m:
            cur = {}
            parts = m.group(1).split(".")
            d = data
            for p in parts[:-1]:
                d = d.setdefault(p, {})
            d.setdefault(parts[-1], []).append(cur)
            continue
        m = re.match(r"^\[\s*([^\]]+?)\s*\]$", line)
        if m:
            cur = data
            for p in m.group(1).split("."):
                cur = cur.setdefault(p.strip().strip('"'), {})
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            k, v = k.strip().strip('"'), v.strip()
            if v.startswith("[") and v.count("[") > v.count("]"):
                key, buf = k, v
                continue
            cur[k] = _value(v)
    return data


def read_toml(path):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        import tomllib  # 3.11+
        return tomllib.loads(raw.decode("utf-8"))
    except ImportError:
        pass
    try:
        import tomli  # type: ignore
        return tomli.loads(raw.decode("utf-8"))
    except ImportError:
        return mini_toml(raw.decode("utf-8"))


def _merge(base, over):
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _from_kit_lib():
    """Use the kit's shared config module when it is installed (lib/brainkit_config.py)."""
    for d in (os.path.join(ROOT, "lib"), os.path.join(BK_HOME, "lib")):
        if os.path.isfile(os.path.join(d, "brainkit_config.py")):
            sys.path.insert(0, d)
            try:
                import brainkit_config  # type: ignore
                fn = getattr(brainkit_config, "cfg", None)
                got = fn() if callable(fn) else None
                return got if isinstance(got, dict) else None
            except BaseException:
                return None
            finally:
                sys.path.remove(d)
    return None


def load_config():
    found = os.path.isfile(config_path())
    data = None
    if os.environ.get("BRAINKIT_OWN_LOADER") != "1":
        data = _from_kit_lib()
    if data is None and found:
        try:
            data = read_toml(config_path())
        except Exception as e:
            sys.stderr.write("brainkit: cannot parse %s: %s\n" % (config_path(), e))
            data = {}
    data = data or {}
    paths = data.get("paths") or {}  # accept the [paths] spelling too
    if paths:
        b = dict(data.get("brain") or {})
        if "brain" in paths and "path" not in b:
            b["path"] = paths["brain"]
        if "hub" in paths and "hub" not in b:
            b["hub"] = paths["hub"]
        data["brain"] = b
    return _merge(DEFAULTS, data), found


CFG, CFG_FOUND = load_config()


def cfg(section, key):
    v = (CFG.get(section) or {}).get(key)
    return DEFAULTS.get(section, {}).get(key) if v is None else v


def enabled(name):
    return bool(cfg("hooks", name))


def _path(p):
    return os.path.normpath(os.path.expanduser(str(p))) if p else ""


HUB = _path(os.environ.get("HUB_DIR") or cfg("brain", "hub"))
BRAIN = _path(os.environ.get("BRAIN_DIR") or cfg("brain", "path"))


def protected(branch):
    return bool(branch) and any(fnmatch.fnmatchcase(branch, p) for p in cfg("git", "protected_branches") or [])


# ---------- output + small helpers ----------
def out(event, decision=None, reason="", context=""):
    h = {"hookEventName": event}
    if decision:
        h["permissionDecision"] = decision
        h["permissionDecisionReason"] = reason
    if context:
        h["additionalContext"] = context
    print(json.dumps({"hookSpecificOutput": h}, separators=(",", ":")))


def ctx(event, text):
    out(event, context=text)


def oneline(s, n):
    s = re.sub(r" +", " ", re.sub(r"[\n\t\r]", " ", s or ""))
    return re.sub(r"^[ -]*", "", s).rstrip()[:n]


def fresh(path, secs):
    try:
        return time.time() - os.path.getmtime(path) < secs
    except OSError:
        return False


def touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a"):
        os.utime(path, None)


def slug(p):
    return re.sub(r"[^A-Za-z0-9]", "-", str(p))


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def append_line(path, line):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(line.rstrip("\n") + "\n")


def platform():
    return os.environ.get("BRAINKIT_PLATFORM") or sys.platform


# ---------- shell parsing ----------
WRAPPERS = {"sudo", "env", "nohup", "time", "command", "exec", "nice", "caffeinate", "xargs", "timeout", "builtin"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
INTERP = SHELLS | {"python", "python3", "node", "perl", "ruby"}
SQL_CLIENTS = {"psql", "mysql", "mongosh", "mongo", "sqlite3", "mariadb"}
OPS = {";", "&&", "||", "|", "&", "|&", "(", ")", "\n", ";;"}
HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")


def strip_heredocs(cmd):
    """Remove heredoc bodies; return (text_without_bodies, [bodies])."""
    keep, bodies, pending, cur = [], [], [], []
    for line in cmd.split("\n"):
        if pending:
            dash, delim = pending[0]
            if (line.lstrip("\t") if dash else line) == delim:
                pending.pop(0)
                bodies.append("\n".join(cur))
                cur = []
            else:
                cur.append(line)
            continue
        keep.append(line)
        for m in HEREDOC.finditer(line):  # skip markers that sit inside quotes on this line
            pre = line[: m.start()]
            if pre.count("'") % 2 == 0 and pre.count('"') % 2 == 0:
                pending.append((m.group(1) == "-", m.group(3)))
    if pending and cur:
        bodies.append("\n".join(cur))
    return "\n".join(keep), bodies


def tokenize(text):
    text = text.replace("\\\n", " ")
    lx = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
    lx.whitespace = " \t\r"
    lx.whitespace_split = True
    lx.commenters = "#"
    try:
        return list(lx)
    except ValueError:  # unbalanced quotes: plain split
        return [t for t in re.split(r"[ \t]+", text.replace("\n", " ; ")) if t]


def segments(text):
    """Pipelines -> list of pipelines, each a list of commands (token lists)."""
    pipes, cur_pipe, cur = [], [], []
    for t in tokenize(text):
        if t in ("|", "|&"):
            cur_pipe.append(cur); cur = []
        elif t in OPS or set(t) <= set(";&|()\n") and t:
            cur_pipe.append(cur); pipes.append(cur_pipe); cur_pipe, cur = [], []
        else:
            cur.append(t)
    cur_pipe.append(cur); pipes.append(cur_pipe)
    return [[c for c in p if c] for p in pipes if any(p)]


def strip_cmd(toks):
    """Drop leading VAR=x assignments and wrapper words."""
    i = 0
    while i < len(toks):
        t = toks[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            i += 1; continue
        b = os.path.basename(t)
        if b in WRAPPERS:
            i += 1
            while i < len(toks) and (toks[i].startswith("-") or (b == "timeout" and re.match(r"^\d", toks[i]))
                                     or re.match(r"^[A-Za-z_]\w*=", toks[i])):
                i += 1
            continue
        break
    return toks[i:]


def walk(cmd, depth=0):
    """Yield (pipeline_index, position, tokens, cd_dir, heredoc_bodies) per simple command, recursing into sh -c."""
    text, bodies = strip_heredocs(cmd)
    cd = None
    for pi, pipe in enumerate(segments(text)):
        for ci, raw in enumerate(pipe):
            toks = strip_cmd(raw)
            if not toks:
                continue
            w = os.path.basename(toks[0])
            if w == "cd" and len(toks) > 1:
                cd = toks[1] if cd is None or os.path.isabs(os.path.expanduser(toks[1])) else os.path.join(cd, toks[1])
            if w in SHELLS and "-c" in toks and depth < 3:
                i = toks.index("-c")
                if i + 1 < len(toks):
                    for item in walk(toks[i + 1], depth + 1):
                        yield item
            yield pi, ci, toks, cd, bodies


def resolve_dir(base, cd, dash_c=None):
    d = base or os.getcwd()
    for part in (cd, dash_c):
        if part:
            p = os.path.expanduser(part.replace("$HOME", HOME).replace("${HOME}", HOME))
            d = p if os.path.isabs(p) else os.path.join(d, p)
    return os.path.normpath(d)


def git(d, *args):
    try:
        r = subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def git_parts(toks):
    """For a git command return (dash_C, subcommand, args)."""
    i, dc = 1, None
    while i < len(toks):
        t = toks[i]
        if t == "-C" and i + 1 < len(toks):
            dc = toks[i + 1] if dc is None else os.path.join(dc, toks[i + 1]); i += 2
        elif t in ("-c", "--git-dir", "--work-tree", "--namespace") and i + 1 < len(toks):
            i += 2
        elif t.startswith("-"):
            i += 1
        else:
            return dc, t, toks[i + 1:]
    return dc, None, []


# ---------- guard-bash ----------
RM_DANGER = {"/", "/*", "~", "~/", "~/*", "$HOME", "${HOME}", "$HOME/", "${HOME}/", "$HOME/*", "${HOME}/*", "/.", "/..", "//"}
FETCH_SUBST = re.compile(r"(?:^|[;&|\n])\s*(?:sudo\s+)?(?:\S*/)?(?:bash|sh|zsh|python3?|node|perl|ruby|source|\.)\s[^;&|\n]*(?:<\(|\$\(|`)\s*(?:curl|wget)\b")
DROP = re.compile(r"\bDROP\s+(TABLE|DATABASE|SCHEMA)\b|dropDatabase\s*\(|\.drop\s*\(\s*\)", re.I)


def check_rm(args):
    flags, targets, end = set(), [], False
    for a in args:
        if a == "--":
            end = True
        elif not end and a.startswith("--"):
            flags |= {"r"} if a == "--recursive" else {"f"} if a == "--force" else set()
        elif not end and a.startswith("-") and len(a) > 1:
            flags |= set(a[1:].lower())
        elif a not in (">", ">>", "<", "2", "&1"):
            targets.append(a)
    if {"r", "f"} <= flags:
        bad = [t for t in targets if t in RM_DANGER or re.sub(r"/+$", "", t) in ("", "~", "$HOME", "${HOME}")
               or os.path.normpath(os.path.expanduser(t)) in ("/", HOME)]
        if bad:
            return "rm -rf on %s would wipe the root or home directory" % bad[0]
    return None


def check_push(args, d):
    force = lease = False
    pos, i = [], 0
    while i < len(args):
        a = args[i]
        if a in ("--force", "-f") or (re.match(r"^-[a-zA-Z]+$", a) and "f" in a):
            force = True
        elif a.startswith("--force-with-lease") or a.startswith("--force-if-includes"):
            lease = True
        elif a in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            i += 1
        elif not a.startswith("-"):
            pos.append(a)
        i += 1
    refs = pos[1:]
    dsts = [(r.startswith("+"), r.lstrip("+").split(":")[-1].replace("refs/heads/", "")) for r in refs]
    if not refs and (force or lease):
        cur = git(d, "branch", "--show-current")
        dsts = [(False, cur)] if cur else []
    for plus, dst in dsts:
        if protected(dst) and (plus or force or lease):
            return "force-push to protected branch '%s' is not allowed (only --force-with-lease to feature branches)" % dst
    return None


def guard_bash(inp):
    if not enabled("guard_bash"):
        return
    cmd = (inp.get("tool_input") or {}).get("command") or ""
    base = inp.get("cwd") or os.getcwd()
    if FETCH_SUBST.search(strip_heredocs(cmd)[0]):
        return out("PreToolUse", "deny", "running a download through <(…) or $(…) runs unreviewed code; save it, read it, then run it")
    ask, sql_seen, all_bodies, by_pipe = None, False, [], {}
    for pi, ci, toks, cd, bodies in walk(cmd):
        all_bodies = bodies
        w, args = os.path.basename(toks[0]), toks[1:]
        by_pipe.setdefault(pi, []).append((ci, w))
        for j, t in enumerate(toks):  # redirect / tee into .env files
            tgt = toks[j + 1] if t in (">", ">>") and j + 1 < len(toks) else None
            if w == "tee" and j > 0 and not t.startswith("-"):
                tgt = t
            if tgt and os.path.basename(tgt).startswith(".env"):
                return out("PreToolUse", "deny", "writing to %s via the shell is blocked (strict .env* rule); ask the user to edit it" % os.path.basename(tgt))
        if w == "rm":
            r = check_rm(args)
            if r:
                return out("PreToolUse", "deny", r)
        elif w == "git":
            dc, sub, gargs = git_parts(toks)
            d = resolve_dir(base, cd, dc)
            if sub == "push":
                r = check_push(gargs, d)
                if r:
                    return out("PreToolUse", "deny", r)
            elif sub == "reset" and "--hard" in gargs:
                cur = git(d, "branch", "--show-current")
                if protected(cur):
                    ask = "git reset --hard on protected branch '%s' discards work; confirm" % cur
        elif w in SQL_CLIENTS:
            sql_seen = True
            for j, a in enumerate(args):
                if a in ("-c", "-e", "--command", "--execute", "--eval") or w == "sqlite3" or a.startswith("--eval=") or a.startswith("--command="):
                    val = a.split("=", 1)[1] if "=" in a and a.startswith("--") else (args[j + 1] if j + 1 < len(args) and a.startswith("-") else a)
                    if DROP.search(val or ""):
                        return out("PreToolUse", "deny", "destructive SQL (DROP) via %s; run it yourself if intended" % w)
    if sql_seen and any(DROP.search(b) for b in all_bodies):
        return out("PreToolUse", "deny", "destructive SQL (DROP) piped into a database client")
    for pi, cmds in by_pipe.items():
        seen_fetch = False
        for ci, w in sorted(cmds):
            if w in ("curl", "wget"):
                seen_fetch = True
            elif seen_fetch and ci > 0 and w in INTERP:
                return out("PreToolUse", "deny", "piping a download straight into %s runs unreviewed code; save it, read it, then run it" % w)
    if ask:
        return out("PreToolUse", "ask", ask)


# ---------- guard-commit ----------
ISSUE = re.compile(r"#\d+|\[no-issue:|/issues/\d+", re.I)
CODE_EXT = re.compile(r"\.(py|js|ts|tsx|jsx|dart|go|rs|sh|java|kt|swift)$")


def guard_commit(inp):
    if not enabled("guard_commit"):
        return
    cmd = (inp.get("tool_input") or {}).get("command") or ""
    base = inp.get("cwd") or os.getcwd()
    for pi, ci, toks, cd, bodies in walk(cmd):
        if os.path.basename(toks[0]) != "git":
            continue
        dc, sub, args = git_parts(toks)
        if sub != "commit":
            continue
        d = resolve_dir(base, cd, dc)
        msgs, has_msg, i = [], False, 0
        while i < len(args):
            a = args[i]
            if a in ("-m", "--message", "-F", "--file") or re.match(r"^-[a-zA-Z]*m$", a):
                has_msg = True
                v = args[i + 1] if i + 1 < len(args) else ""
                if a in ("-F", "--file"):
                    try:
                        with open(v if os.path.isabs(v) else os.path.join(d, v)) as f:
                            v = f.read()
                    except Exception:
                        v = ""
                msgs.append(v); i += 2; continue
            if a.startswith("--message="):
                has_msg = True; msgs.append(a.split("=", 1)[1])
            i += 1
        text = "\n".join(msgs)
        if "$(" in text or "<<" in text:  # message built from a heredoc
            text += "\n" + "\n".join(bodies) + "\n" + cmd
        if cfg("git", "require_issue_ref") and has_msg and not ISSUE.search(text):
            return out("PreToolUse", "deny",
                       "Commit message needs an issue reference (#123, or a /issues/123 URL) or '[no-issue: <reason>]' "
                       "([git].require_issue_ref is on). Find one with `gh issue list --search <keywords>`; if none fits, create it first.")
        note = ""
        if cfg("git", "simplify_hint"):
            code = [f for f in git(d, "diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines() if CODE_EXT.search(f)]
            if code:
                note = "%d staged code file(s) in repo %s (e.g. %s). If not already done, consider /simplify on them before this commit." % (
                    len(code), os.path.basename(d), ", ".join(code[:5]))
        leak = gitleaks(d)
        if leak:
            return out("PreToolUse", "deny", "gitleaks found possible secrets in staged files: %s. Unstage or remove them; values not shown." % leak, note)
        if note:
            return out("PreToolUse", context=note)
        return


def gitleaks(d):
    exe = os.environ.get("GITLEAKS_BIN") or shutil.which("gitleaks")
    if not exe or not git(d, "rev-parse", "--git-dir"):
        return None
    os.makedirs(STATE, exist_ok=True)
    rep = os.path.join(STATE, "gitleaks-%d.json" % os.getpid())
    try:
        r = subprocess.run([exe, "protect", "--staged", "--no-banner", "--redact", "--report-format", "json",
                            "--report-path", rep, "--source", d], capture_output=True, text=True, timeout=8)
        if r.returncode == 1:
            files = sorted({f.get("File", "?") for f in (load_json(rep, None) or [{"File": "(see gitleaks protect --staged)"}])})
            return ", ".join(files[:10])
    except Exception:
        return None
    finally:
        try:
            os.remove(rep)
        except OSError:
            pass
    return None


# ---------- guard-gh ----------
GH_WRITE = {
    "issue": {"create", "edit", "comment", "close", "reopen", "delete", "transfer", "lock", "unlock", "pin", "unpin", "develop"},
    "pr": {"create", "edit", "comment", "merge", "close", "reopen", "review", "ready", "lock", "unlock"},
    "release": {"create", "edit", "delete", "upload"},
    "label": {"create", "edit", "delete", "clone"},
    "repo": {"edit", "delete", "rename", "archive", "create"},
    "workflow": {"run", "enable", "disable"},
    "run": {"rerun", "cancel", "delete"},
    "secret": {"set", "delete"}, "variable": {"set", "delete"},
}


def owner_of_url(u):
    m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", u or "")
    return (m.group(1), m.group(2)) if m else (None, None)


def is_template(owner, repo):
    cache = os.path.join(STATE, "gh-template", "%s__%s" % (owner, repo))
    if fresh(cache, 86400):
        try:
            with open(cache) as f:
                return f.read().strip() == "true"
        except OSError:
            pass
    try:
        r = subprocess.run(["gh", "repo", "view", "%s/%s" % (owner, repo), "--json", "isTemplate", "-q", ".isTemplate"],
                           capture_output=True, text=True, timeout=4)
        v = r.stdout.strip()
    except Exception:
        return False
    if v in ("true", "false"):
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w") as f:
            f.write(v)
    return v == "true"


def guard_gh(inp):
    if not enabled("guard_gh"):
        return
    owners = {o.lower() for o in cfg("git", "allowed_owners") or []}
    cmd = (inp.get("tool_input") or {}).get("command") or ""
    base = inp.get("cwd") or os.getcwd()
    for pi, ci, toks, cd, bodies in walk(cmd):
        if os.path.basename(toks[0]) != "gh" or len(toks) < 2:
            continue
        grp, sub = toks[1], (toks[2] if len(toks) > 2 else "")
        args = toks[2:]
        owner = repo = None
        if grp == "api":
            method = next((args[j + 1] for j, a in enumerate(args) if a in ("-X", "--method") and j + 1 < len(args)), "")
            write = method.upper() in ("POST", "PATCH", "PUT", "DELETE") or any(a in ("-f", "-F", "--field", "--raw-field", "--input") for a in args)
            path = next((a for a in args if not a.startswith("-") and "/" in a), "")
            if not write or path.startswith("graphql") or path == "":
                continue  # reads, and graphql (project board mutations), pass
            m = re.match(r"^/?repos/([^/]+)/([^/]+)", path)
            if m:
                owner, repo = m.group(1), m.group(2)
            else:
                m = re.match(r"^/?(orgs|users)/([^/]+)", path)
                owner = m.group(2) if m else None
        elif grp == "project":
            j = args.index("--owner") if "--owner" in args else -1
            owner = args[j + 1] if 0 <= j < len(args) - 1 else None
            if owner is None or owner == "@me":
                continue
        elif sub in GH_WRITE.get(grp, ()):
            for j, a in enumerate(args):
                if a in ("-R", "--repo") and j + 1 < len(args):
                    owner, _, repo = args[j + 1].rpartition("/")
                    owner = owner.split("/")[-1]
                elif a.startswith("--repo="):
                    owner, _, repo = a.split("=", 1)[1].rpartition("/")
            if not owner:
                for a in args[1:]:
                    m = re.match(r"https://github\.com/([^/\s]+)/([^/\s]+)", a)
                    if m:
                        owner, repo = m.group(1), m.group(2)
                        break
            if not owner:
                owner, repo = owner_of_url(git(resolve_dir(base, cd), "remote", "get-url", "origin"))
            if grp == "repo" and sub == "create":
                continue
        else:
            continue
        if not owner:
            if owners:
                return out("PreToolUse", "deny", "gh write: could not tell which repo this targets; pass -R owner/repo explicitly")
            continue
        if owners and owner.lower() not in owners:
            return out("PreToolUse", "deny", "gh write to %s/%s blocked: owner is not in [git].allowed_owners (%s); template/upstream protection"
                       % (owner, repo or "*", ", ".join(sorted(owners))))
        if repo and is_template(owner, repo):
            return out("PreToolUse", "deny", "gh write to %s/%s blocked: that repo is a template" % (owner, repo))


# ---------- guard-worktree ----------
def guard_worktree(inp):
    if not enabled("guard_worktree") or not HUB:
        return  # the sibling-worktree convention only applies to a hub of repos
    cmd = (inp.get("tool_input") or {}).get("command") or ""
    base = inp.get("cwd") or os.getcwd()
    for pi, ci, toks, cd, bodies in walk(cmd):
        if os.path.basename(toks[0]) != "git":
            continue
        dc, sub, args = git_parts(toks)
        if sub != "worktree" or not args or args[0] != "add":
            continue
        d = resolve_dir(base, cd, dc)
        if os.path.realpath(d) == os.path.realpath(HUB):
            return out("PreToolUse", "ask", "git worktree add from the hub root; run it from inside the repo (git -C <repo>) so the worktree lands next to it")
        gd, common = git(d, "rev-parse", "--absolute-git-dir"), git(d, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if gd and common and os.path.normpath(gd) != os.path.normpath(common):
            return out("PreToolUse", "deny", "this cwd is already a linked worktree; add new worktrees from the main checkout (%s)" % os.path.dirname(common))
        top = git(d, "rev-parse", "--show-toplevel") or d
        pos, i = [], 1
        while i < len(args):
            a = args[i]
            if a in ("-b", "-B", "--reason", "--orphan"):
                i += 2; continue
            if not a.startswith("-"):
                pos.append(a)
            i += 1
        if not pos:
            continue
        tgt = os.path.normpath(os.path.join(d, os.path.expanduser(pos[0])))
        tgt = os.path.join(os.path.realpath(os.path.dirname(tgt)), os.path.basename(tgt))
        top = os.path.realpath(top)
        name = os.path.basename(top)
        if os.path.dirname(tgt) != os.path.dirname(top) or not re.match(r"^%s-.+-wt$" % re.escape(name), os.path.basename(tgt)):
            return out("PreToolUse", "ask", "worktree target %s is not ../%s-<slug>-wt next to the repo; confirm or use that layout" % (tgt, name))


# ---------- guard-files ----------
KEY_FILES = re.compile(r"^(id_(rsa|dsa|ecdsa|ed25519)|credentials\.json|\.secrets|.*service[-_]account.*\.json|.*\.(pem|key|p12|pfx))$", re.I)
PREFIX = [
    ("Anthropic key", r"sk-ant-[A-Za-z0-9_-]{20,}"),
    ("OpenAI-style key", r"\bsk-(proj-)?[A-Za-z0-9_-]{20,}"),
    ("Google API key", r"AIza[0-9A-Za-z_-]{30,}"),
    ("GitHub token", r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,}"),
    ("Slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("AWS key id", r"\bAKIA[0-9A-Z]{16}\b"),
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
ASSIGN = re.compile(r"""(?i)\b([\w.-]*(?:api[_-]?key|secret|token|passw(?:or)?d|private[_-]?key|access[_-]?key|mongodb_uri))\b['"]?\s*[:=]\s*(['"]?)([^\s'"]+)""")
URI_CRED = re.compile(r"(?i)\b(mongodb(?:\+srv)?|postgres(?:ql)?|mysql|redis|amqp)://[^:/\s@]+:([^@\s]+)@")
ALLOW = re.compile(r"(?i)test|dummy|example|placeholder|changeme|change_me|sample|fake|xxx|your[_-]|<[^>]*>|\$\{|\$\(|\{\{|os\.environ|process\.env|getenv|secretmanager|redacted|\*\*\*")


def secret_hit(text):
    for kind, pat in PREFIX:
        m = re.search(pat, text)
        if m and not ALLOW.search(text[max(0, m.start() - 40): m.end() + 10]):
            return kind
    for m in ASSIGN.finditer(text):
        val = m.group(3)
        if len(val) >= 12 and re.search(r"\d", val) and re.search(r"[A-Za-z]", val) and not ALLOW.search(val) \
                and re.match(r"^[A-Za-z0-9_/+=.:@-]+$", val) and not re.match(r"^[\w.]+\(", val):
            if m.group(2) or "=" in m.group(0):
                return "hard-coded %s" % m.group(1)
    for m in URI_CRED.finditer(text):
        if not ALLOW.search(m.group(2)):
            return "credentials inside a %s URI" % m.group(1)
    return None


def guard_files(inp):
    if not enabled("guard_files"):
        return
    ti = inp.get("tool_input") or {}
    path = ti.get("file_path") or ti.get("notebook_path") or ""
    b = os.path.basename(path)
    if b.startswith(".env"):
        return out("PreToolUse", "deny", "%s is protected (strict .env* rule, includes .env.example); ask the user to edit it" % b)
    if KEY_FILES.match(b) and not b.endswith(".pub"):
        return out("PreToolUse", "deny", "%s looks like a key/credential file and is protected" % b)
    parts = [ti.get("content"), ti.get("new_string"), ti.get("new_source")] + [e.get("new_string") for e in ti.get("edits") or [] if isinstance(e, dict)]
    text = "\n".join(p for p in parts if isinstance(p, str))
    hit = secret_hit(text) if text else None
    if hit:
        return out("PreToolUse", "deny", "possible secret (%s) in the new content of %s; use env vars or a secret manager. "
                   "Dummy values pass if they say test/dummy/example/placeholder/changeme." % (hit, b))


# ---------- artifact capture ----------
def kebab(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")[:60] or "artifact"


def artifact(inp):
    if not enabled("artifact_capture"):
        return
    ti, tr = inp.get("tool_input") or {}, inp.get("tool_response")
    if ti.get("action", "publish") != "publish" or ti.get("asset") or not ti.get("file_path"):
        return
    src = ti["file_path"]
    text = tr if isinstance(tr, str) else json.dumps(tr or "") + " " + str(inp.get("tool_output") or "")
    trd = tr if isinstance(tr, dict) else {}
    url = trd.get("url") or ti.get("url")
    if not url:
        m = re.search(r"https://claude\.ai/(?:code/)?artifact/[A-Za-z0-9-]+", text)
        url = m.group(0) if m else ""
    if not url or not os.path.isfile(src):
        return
    title = trd.get("title") or ti.get("title") or ""
    if not title:
        with open(src, errors="ignore") as f:
            m = re.search(r"<title>(.*?)</title>", f.read(20000), re.S | re.I)
        title = m.group(1).strip() if m else os.path.splitext(os.path.basename(src))[0]
    root = os.path.join(BRAIN, "artifacts")
    os.makedirs(root, exist_ok=True)
    name = None
    for d in sorted(os.listdir(root)):
        if (load_json(os.path.join(root, d, "meta.json"), {}) or {}).get("url") == url:
            name = d; break
    if not name:
        name = kebab(title)
        if os.path.exists(os.path.join(root, name)):
            name = "%s-%s" % (name, kebab(url.rsplit("/", 1)[-1])[:8])
    adir = os.path.join(root, name)
    os.makedirs(adir, exist_ok=True)
    ext = ".md" if src.endswith(".md") else ".html"
    shutil.copyfile(src, os.path.join(adir, "index" + ext))
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    mp = os.path.join(adir, "meta.json")
    meta = load_json(mp, None) or {"created": now}
    meta.update({"url": url, "title": title, "updated": now, "account": meta.get("account", ""),
                 "project": os.path.basename(inp.get("cwd") or ""), "session": inp.get("session_id", ""),
                 "source": src, "share_state": meta.get("share_state", "private")})
    with open(mp, "w") as f:
        json.dump(meta, f, indent=2)
    idx = os.path.join(root, "INDEX.md")
    if os.path.exists(idx):
        with open(idx) as f:
            lines = f.read().splitlines()
    else:
        lines = ["# Artifacts", "", "Captured by the brainkit artifact hook on every Artifact publish.", ""]
    line = "- [%s](%s/index%s) | %s | %s | updated %s" % (title.replace("|", "/"), name, ext, url, meta["project"], now[:10])
    key = "](%s/index" % name
    lines = [l for l in lines if key not in l] + [line]
    with open(idx, "w") as f:
        f.write("\n".join(lines) + "\n")
    append_line(os.path.join(LOGS, "artifacts.jsonl"), json.dumps(
        {"ts": now, "sid": inp.get("session_id", ""), "cwd": inp.get("cwd", ""), "url": url, "title": title, "slug": name}))


# ---------- notify ----------
# Categories: A needs input | A-late still unanswered | B permission denial | C long turn done | D API-error turn end
#             E context critical.  phone_c (or PHONE_C=1) makes C phone-eligible.  NOTIFY_DRY=1 prints only.
NOTIFY = {"A": (60, "Ping"), "A-late": (3600, "Ping"), "B": (600, "Basso"), "C": (60, "Glass"),
          "D": (300, "Basso"), "E": (86400, "Funk")}


def _hm(s):
    try:
        h, m = str(s).split(":")[:2]
        return int(h) * 60 + int(m)
    except Exception:
        return None


def quiet():
    qh = cfg("notify", "quiet_hours") or []
    if isinstance(qh, str):
        qh = qh.replace(" ", "").split("-")
    if len(qh) != 2:
        return False
    a, b = _hm(qh[0]), _hm(qh[1])
    if a is None or b is None or a == b:
        return False
    h = os.environ.get("NOTIFY_HOUR")
    if h is not None and h.strip().isdigit():
        now = int(h) * 60
    else:
        t = time.localtime()
        now = t.tm_hour * 60 + t.tm_min
    return a <= now < b if a < b else (now >= a or now < b)


def keychain_get(service, account):
    """Read a secret from the OS store; never logged, never printed."""
    if not service or not account:
        return ""
    if platform() == "darwin":
        cmd = ["security", "find-generic-password", "-s", service, "-a", account, "-w"]
    else:
        cmd = ["secret-tool", "lookup", "service", service, "account", account]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _ascii(s):
    import unicodedata
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def notify(cat, title, body, sid="none", phone_c=False):
    """Send one notification. Returns the DRY line in dry mode, else ''."""
    win, snd = NOTIFY.get(cat, (60, "Pop"))
    sid = sid or "none"
    log = lambda m: append_line(os.path.join(LOGS, "notify.log"), "%s %s %s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), cat, sid[:8], m))
    mark = os.path.join(STATE, "notified", "%s.%s" % (sid, cat))
    if fresh(mark, win):
        log("dedup"); return ""
    touch(mark)
    q = quiet()
    here = os.path.exists(os.path.join(STATE, "present")) and not q
    plat = platform()
    if q or plat != "darwin":
        snd = ""
    if not cfg("notify", "desktop"):
        desk = "none"
    elif plat == "darwin":
        desk = "terminal-notifier" if shutil.which("terminal-notifier") else "osascript"
    elif shutil.which("notify-send"):
        desk = "notify-send"
    else:
        desk = "none"
    phone = "none"
    if not here and (cat in ("A-late", "B", "D", "E") or (cat == "C" and (phone_c or os.environ.get("PHONE_C") == "1"))):
        phone = "ntfy"
    topic = ""
    if phone == "ntfy":
        acct = cfg("notify", "ntfy_keychain_account")
        topic = keychain_get(cfg("secrets", "keychain_service"), acct) if acct else ""
        if not topic:
            phone = "skip-no-topic"
            log("ntfy skipped: no secret %s/%s in the OS store" % (cfg("secrets", "keychain_service"), acct or "-"))
    if os.environ.get("NOTIFY_DRY", "0") == "1":
        log("dry desktop=%s phone=%s" % (desk, phone))
        return "DRY cat=%s desktop=%s sound=%s phone=%s title=%s body=%s" % (cat, desk, snd or "none", phone, title, body)
    dn = subprocess.DEVNULL
    try:
        if snd and shutil.which("afplay"):
            subprocess.Popen(["afplay", "/System/Library/Sounds/%s.aiff" % snd], stdout=dn, stderr=dn)
        if desk == "terminal-notifier":
            subprocess.run(["terminal-notifier", "-title", title, "-message", body, "-subtitle", sid[:8],
                            "-group", "%s-%s" % (cat, sid[:8])], stdout=dn, stderr=dn, timeout=5)
        elif desk == "osascript":
            subprocess.run(["osascript", "-e", "on run a", "-e", "display notification (item 2 of a) with title (item 1 of a)",
                            "-e", "end run", title, body], stdout=dn, stderr=dn, timeout=5)
        elif desk == "notify-send":
            subprocess.run(["notify-send", title, body], stdout=dn, stderr=dn, timeout=5)
    except Exception:
        log("desktop send failed")
    if phone == "ntfy":
        prio = "high" if cat in ("B", "D", "E", "A-late") else "default"
        server = str(cfg("notify", "ntfy_server") or "https://ntfy.sh").rstrip("/")
        try:
            r = subprocess.run(["curl", "-s", "-m", "5", "-o", "/dev/null", "-H", "Title: " + " ".join(_ascii(title).split()), "-H", "Priority: " + prio,
                                "-H", "Tags: claude,%s" % cat, "--data-binary", "@-", "%s/%s" % (server, topic)],
                               input=body.encode(),
                               stdout=dn, stderr=dn, timeout=8)
            if r.returncode != 0:
                log("ntfy send failed")
        except Exception:
            log("ntfy send failed")
    log("sent desktop=%s phone=%s" % (desk, phone))
    return ""


# ---------- hookd: session dispatcher ----------
def read_fm(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return {}
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    fm = {}
    if m:
        for ln in m.group(1).splitlines():
            if ":" in ln and not ln.startswith((" ", "-")):
                k, v = ln.split(":", 1)
                fm[k.strip()] = v.strip()
    return fm


def _pointer_text(label, path):
    p = load_json(path, {}) or {}
    lines = ["%s: %s" % (label, path)]
    for key, name in (("handoff", "Handoff"), ("summary", "Summary")):
        v = p.get(key)
        if v:
            lines.append("%s: %s" % (name, (v if isinstance(v, str) else json.dumps(v))[:1500]))
    return "\n".join(lines)


def resume_pointer(cwd, sid):
    """1. this session's pointer, 2. the list when several live threads share the folder, 3. the folder pointer."""
    latest = os.path.join(BRAIN, "checkpoints", "LATEST")
    tail = "Open threads: %s" % os.path.join(BRAIN, "now.md")
    if sid:
        f = os.path.join(latest, "sid-%s.json" % sid[:8])
        if isinstance(load_json(f, None), dict):
            return _pointer_text("Resume pointer (this session)", f) + "\n" + tail
    real = os.path.realpath(cwd) if cwd else ""
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir") if cwd else ""
    canon = os.path.dirname(common) if common else ""
    here = {x for x in (real, canon, os.path.realpath(canon) if canon else "") if x}
    live = []
    for h in sorted(glob.glob(os.path.join(BRAIN, "threads", "*", "handoff.md"))):
        fm = read_fm(h)
        if fm.get("status", "live") == "live" and here & {x for x in (fm.get("cwd", ""), fm.get("git_root", "")) if x}:
            live.append(os.path.basename(os.path.dirname(h)))
    if len(live) >= 2:
        return "Several live threads in this folder:\n%s\nRun /safai-resume <name> to pick one.\n%s" % ("\n".join(live), tail)
    keys = []
    for k in (slug(cwd), slug(real), slug(canon) if canon else ""):
        if k and k not in keys:
            keys.append(k)
    for k in keys:
        f = os.path.join(latest, "%s.json" % k)
        if os.path.isfile(f):
            return _pointer_text("Resume pointer", f) + "\n" + tail
    if cfg("index", "include_claude_memory"):
        pdir = os.environ.get("CLAUDE_PROJECTS_DIR") or os.path.join(CLAUDE_HOME, "projects")
        for k in keys:
            cands = glob.glob(os.path.join(pdir, k, "memory", "safai_checkpoint_*.md"))
            if cands:
                return "Resume pointer: %s (newest safai checkpoint)\n%s" % (max(cands, key=os.path.getmtime), tail)
    return "Resume pointer: none found for this folder\n" + tail


def _last_text(tp):
    try:
        with open(tp, errors="ignore") as f:
            lines = f.readlines()[-200:]
    except Exception:
        return ""
    last = ""
    for ln in lines:
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if r.get("type") == "assistant":
            for c in (r.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "text":
                    last = c.get("text") or last
    return last


def session_file(sid):
    return os.path.join(STATE, "sessions", "%s.json" % sid)


def hookd(event, inp):
    if event == "artifact":
        return artifact(inp)
    sid = inp.get("session_id") or ""
    if not sid:
        return
    f = session_file(sid)
    if event == "end":
        for p in [f, os.path.join(STATE, "ctx", sid), os.path.join(STATE, "ctx", sid + ".notified"),
                  os.path.join(STATE, "milestone", sid), os.path.join(STATE, "hinted", sid)] + \
                glob.glob(os.path.join(STATE, "notified", glob.escape(sid) + ".*")):
            try:
                os.remove(p)
            except OSError:
                pass
        return
    st = load_json(f, {}) or {}
    cwd = inp.get("cwd") or ""
    branch = git(cwd, "branch", "--show-current") if cwd else ""
    now = int(time.time())
    status = st.get("status", "working")
    task, title, last, msg = st.get("task", ""), st.get("title", ""), st.get("last", ""), st.get("msg", "")
    tstart = int(st.get("turn_started") or 0)
    who = "%s%s · %s" % (os.path.basename(cwd), " (%s)" % branch if branch else "", title or task[:40])
    lines = []

    def note(cat, t, b, phone_c=False):
        r = notify(cat, t, b, sid, phone_c)
        if r:
            lines.append(r)

    if event == "start":
        status = "working"
        src = inp.get("source") or ""
        if src in ("clear", "compact"):
            ctx("SessionStart", resume_pointer(cwd, sid))
        elif not CFG_FOUND and not os.path.exists(os.path.join(STATE, "hinted", sid)):
            touch(os.path.join(STATE, "hinted", sid))
            ctx("SessionStart", "brainkit: no config at %s, so hooks run on defaults. Run `brainkit init` to set it up." % config_path())
    elif event == "prompt":
        status, tstart = "working", now
        task = oneline(inp.get("prompt") or "", 120)
        title = title or oneline(inp.get("prompt") or "", 40)
    elif event == "notify":
        m = oneline(inp.get("message") or "", 200)
        nt = inp.get("notification_type") or ""
        if nt == "agent_completed":
            note("C", "DONE · " + who, m)
        elif nt in ("idle_prompt", "auth_success", "elicitation_complete", "elicitation_response") or nt.startswith("quota_"):
            pass
        else:
            status, msg = "needs_attention", m
            note("A", "INPUT · " + who, m)
            if not os.path.exists(os.path.join(STATE, "present")) or quiet():  # away: re-check later, phone if still unanswered
                try:
                    subprocess.Popen([sys.executable, "-I", os.path.realpath(__file__), "late", os.environ.get("HOOKD_LATE_SECS", "300"),
                                      f, str(now), "STILL WAITING · " + who, m, sid],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                except Exception:
                    pass
    elif event == "stop":
        status = "waiting_for_you"
        last = inp.get("last_assistant_message") or ""
        if not last and inp.get("transcript_path"):
            last = _last_text(inp["transcript_path"])
        last = oneline(last, 240)
        dur = now - tstart if tstart > 0 else 0
        if dur >= int(os.environ.get("HOOKD_LONG_SECS", "600")):
            note("C", "DONE %dm · %s" % (dur // 60, who), last[:140], phone_c=dur >= 1800)
    elif event == "stopfail":
        em = oneline(inp.get("error_message") or "", 100)
        status, msg = "needs_attention", "FAILED %s: %s" % (inp.get("error_type") or "", em)
        note("D", "FAILED %s · %s" % (inp.get("error_type") or "", who), em)
    elif event == "denied":
        ti = inp.get("tool_input") or {}
        tin = ti.get("command") or ti.get("file_path") or ti.get("url") or json.dumps(ti) if isinstance(ti, dict) else str(ti)
        tin = redact(str(tin))[:300]  # denied commands can carry secrets; this is logged and pushed to the phone
        tool, reason = inp.get("tool_name") or "", inp.get("reason") or ""
        append_line(os.path.join(LOGS, "denials.jsonl"), json.dumps(
            {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sid": sid, "cwd": cwd, "tool": tool, "input": tin, "reason": reason}))
        note("B", "DENIED · " + who, "%s: %s · %s" % (tool, tin[:80], reason[:100]))
    else:
        return
    st.update({"session_id": sid, "status": status, "cwd": cwd, "branch": branch, "task": task, "last": last,
               "msg": msg, "ts": now, "title": title, "turn_started": tstart})
    write_json(f, st)
    if lines:
        print("\n".join(lines))


def late(args):
    """late <secs> <session file> <ts> <title> <body> <sid>: phone if the prompt is still unanswered."""
    secs, f, ts, title, body, sid = args[:6]
    time.sleep(float(secs))
    st = load_json(f, {}) or {}
    if st.get("status") == "needs_attention" and str(st.get("ts")) == ts:
        notify("A-late", title, body, sid)


# ---------- ctx-guard ----------
def ctx_guard(ev, inp):
    if not enabled("ctx_guard"):
        return
    sid = inp.get("session_id") or ""
    if not sid or inp.get("agent_id"):  # the bridge holds the main session's number, not a subagent's
        return
    bridge = ""
    for d in (os.environ.get("CTX_BRIDGE_DIR", ""), os.environ.get("TMPDIR", ""), "/tmp"):
        p = os.path.join(d, "claude-ctx-%s.json" % sid) if d else ""
        if p and os.path.isfile(p):
            bridge = p; break
    if not bridge:
        return  # no statusline bridge: nothing to read
    b = load_json(bridge, None)
    if not isinstance(b, dict):
        return
    used, ts = int(float(b.get("used_pct") or 0)), int(float(b.get("timestamp") or 0))
    if time.time() - ts > 600:
        return  # stale bridge (statusline not refreshing)
    warn, crit = int(cfg("context", "warn_pct")), int(cfg("context", "critical_pct"))
    lvl = 2 if used >= crit else 1 if used >= warn else 0
    sf = os.path.join(STATE, "ctx", sid)
    os.makedirs(os.path.dirname(sf), exist_ok=True)
    try:
        with open(sf) as fh:
            pl, pn = (int(x) for x in fh.read().split()[:2])
    except Exception:
        pl, pn = 0, 0
    if lvl == 0:
        with open(sf, "w") as fh:
            fh.write("0 0\n")
        return
    if lvl > pl or pn >= 4:
        with open(sf, "w") as fh:
            fh.write("%d 0\n" % lvl)
        if lvl == 2:
            ctx(ev, "CONTEXT CRITICAL: %d%% of the usable context is used. Run /safai now (checkpoint before auto-compaction), then continue from the checkpoint." % used)
            nf = sf + ".notified"
            if not os.path.exists(nf):
                touch(nf)
                s = load_json(session_file(sid), {}) or {}
                name = os.path.basename(s.get("cwd") or "") + (" (%s)" % s["branch"] if s.get("branch") else "")
                notify("E", "CONTEXT %d%% · %s" % (used, name or "session"), "run /safai", sid)
        else:
            ctx(ev, "CONTEXT WARNING: %d%% of the usable context is used. Finish the current step, then run /safai to checkpoint." % used)
    else:
        with open(sf, "w") as fh:
            fh.write("%d %d\n" % (pl, pn + 1))


# ---------- milestone ----------
def tracker_on():
    return str(cfg("tracker", "kind") or "none").lower() != "none"


def milestone(inp):
    if not enabled("milestone"):
        return
    sid, tool = inp.get("session_id") or "x", inp.get("tool_name") or ""
    ti = inp.get("tool_input") or {}
    if tool == "Bash":
        pats = [r"\s+".join(map(re.escape, p.split())) for p in cfg("hooks", "milestone_commands") or [] if p.strip()]
        if not pats or not re.search(r"(^|[;&|(])\s*(%s)" % "|".join(pats), ti.get("command") or ""):
            return
    elif tracker_on() and cfg("tracker", "mcp_name") and tool.startswith("mcp__%s__" % cfg("tracker", "mcp_name")):
        if ti.get("status") != "done":
            return
    else:
        return
    m = os.path.join(STATE, "milestone", sid)
    if fresh(m, 900):
        return
    touch(m)
    ctx("PostToolUse", "MILESTONE: run /close-session --milestone (brain now.md + thread handoff%s)" % (" + tracker" if tracker_on() else ""))


# ---------- prompt-router ----------
CHECKPOINT_RE = re.compile(r"(close|end|wrap( |-)?up|finish|stop)( (this|the|my))? (session|chat|conversation|for (today|now))|checkpoint|wrap( |-)?up|/?safai|that'?s all|done for (today|the day|now)|wind (it )?down|update (my |the )?tracker|sync (my |the )?tracker")
PERMISSION_RE = re.compile(r"explicit(ly)? (give |grant )?(you )?(the )?permission|you have my (explicit )?permission|i (give|grant) (you )?(explicit )?permission|permission (is )?granted|go ahead and (merge|deploy|push|delete|force|drop|reset|publish)|you (are|'re) allowed to|i allow (you|that|it)|you may (merge|deploy|push|delete|force)")
CLOSE_RE = re.compile(r"close (the|this) session|wrap( |-)?up|end of (the )?day|close-session")


def prompt_router(inp):
    if not enabled("prompt_router"):
        return
    p = (inp.get("prompt") or "").lower()
    lines = []
    if tracker_on() and CHECKPOINT_RE.search(p):
        name = cfg("tracker", "mcp_name")
        lines.append("TRACKER CHECKPOINT: before (or while) answering, sync your tracker%s for the work done in this session: "
                     "reuse matching items, capture any meaningful deliverable not yet recorded, mark done only finished and verified work. "
                     "No secrets. Then tell the user in one short list what was synced." % (" (MCP: %s)" % name if name else ""))
    if PERMISSION_RE.search(p):
        lines.append("The user granted a scoped permission in this prompt: apply it only to the named action. If it should persist, "
                     "reply with the narrowest permission rule and suggest adding it with /update-config (the user runs that, not you).")
    if CLOSE_RE.search(p):
        lines.append("Run /close-session")
    if lines:
        ctx("UserPromptSubmit", "\n".join(lines))


# ---------- size-guard ----------
def size_guard(inp):
    if not enabled("size_guard"):
        return
    f = (inp.get("tool_input") or {}).get("file_path") or ""
    if not os.path.isfile(f):
        return
    with open(f, "rb") as fh:
        data = fh.read()
    b, l = len(data), data.count(b"\n")
    base = os.path.basename(f)
    mb, ml, nb = int(cfg("hooks", "memory_max_bytes")), int(cfg("hooks", "memory_max_lines")), int(cfg("hooks", "now_max_bytes"))
    if base == "MEMORY.md" and (b > mb or l > ml):
        ctx("PostToolUse", "SIZE: %s is %d bytes / %d lines (budget %d bytes / %d lines). Move detail into topic files and keep one short line per memory." % (f, b, l, mb, ml))
    elif base == "now.md" and b > nb:
        ctx("PostToolUse", "SIZE: %s is %d bytes (budget %d bytes). Move finished or detailed threads into handoff/topic files; keep now.md to open threads only." % (f, b, nb))


# ---------- audit-log ----------
REDACT = [
    (re.compile(r"(?i)((?:bearer|basic)\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1***"),
    (re.compile(r"""(?i)((?:token|passw(?:or)?d|secret|api[_-]?key|access[_-]?key|private[_-]?key|\bpat|auth|credential|client[_-]?secret|key)[A-Za-z0-9_]*["']?\s*[=:]\s*)("[^"]*"|'[^']*'|[^\s;&|]+)"""), r"\1***"),
    (re.compile(r"(?i)(--?(?:password|passwd|token|secret|api-key|key)[= ])\S+"), r"\1***"),
    (re.compile(r"(://[^:/\s@]+:)[^@\s]+@"), r"\1***@"),
    (re.compile(r"(sk-ant-|sk-|ghp_|gho_|github_pat_|xox[abprs]-|AIza|AKIA)[A-Za-z0-9_-]{8,}"), "***"),
]


def redact(s):
    for rx, rep in REDACT:
        s = rx.sub(rep, s)
    return s


def audit_log(inp):
    if not enabled("audit_log"):
        return
    log = os.path.join(LOGS, "command-audit.jsonl")
    cmd = redact((inp.get("tool_input") or {}).get("command") or "")[:500]
    append_line(log, json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sid": inp.get("session_id") or "",
                                 "cwd": inp.get("cwd") or "", "cmd": cmd}))
    mx = int(os.environ.get("AUDIT_MAX_BYTES", "20971520"))
    lock = log + ".lock"
    if os.path.getsize(log) > mx:
        try:
            os.mkdir(lock)
        except OSError:
            return
        try:
            for i in range(9, 0, -1):
                if os.path.exists("%s.%d.gz" % (log, i)):
                    os.replace("%s.%d.gz" % (log, i), "%s.%d.gz" % (log, i + 1))
            if os.path.exists(log + ".11.gz"):
                os.remove(log + ".11.gz")
            with open(log, "rb") as src, gzip.open(log + ".1.gz", "wb") as dst:
                shutil.copyfileobj(src, dst)
            os.remove(log)
        finally:
            os.rmdir(lock)


# ---------- backup-transcript ----------
def backup_transcript(args, inp):
    dest = os.path.join(BK_HOME, "transcript-backups")
    if args and args[0] == "--prune":  # manual only; the settings fragment never passes it
        if not os.path.isdir(dest):
            return
        cutoff = time.time() - int(os.environ.get("PRUNE_DAYS", "30")) * 86400
        files = [os.path.join(dest, n) for n in os.listdir(dest) if os.path.isfile(os.path.join(dest, n))]
        for p in files:
            if os.path.getmtime(p) < cutoff:
                print(p); os.remove(p)
        files = sorted((p for p in files if os.path.exists(p)), key=os.path.getmtime)
        cap = int(os.environ.get("PRUNE_MAX_MB", "2048")) * 1024 * 1024
        while files and sum(os.path.getsize(p) for p in files) > cap:
            p = files.pop(0)
            print(p); os.remove(p)
        return
    if not enabled("backup_transcript"):
        return
    tp, sid = inp.get("transcript_path") or "", inp.get("session_id") or "nosid"
    if not tp or not os.path.isfile(tp):
        return
    os.makedirs(dest, exist_ok=True)
    name = "%s-%s-%s.jsonl.gz" % (time.strftime("%Y%m%d-%H%M%S"), sid[:8], (args[0] if args else "manual"))
    with open(tp, "rb") as src, gzip.open(os.path.join(dest, name), "wb") as dst:
        shutil.copyfileobj(src, dst)


# ---------- post-issue ----------
def post_issue(inp):
    if not enabled("post_issue") or not cfg("board", "enabled"):
        return
    tr = inp.get("tool_response")
    parts = []
    if isinstance(tr, dict):
        parts.append(str(tr.get("stdout") or ""))
    elif isinstance(tr, str):
        parts.append(tr)
    if inp.get("tool_output") is not None:
        parts.append(str(inp["tool_output"]))
    urls = re.findall(r"https://github\.com/[^/ \s]+/[^/ \s]+/issues/[0-9]+", "\n".join(parts))
    if not urls:
        return
    url = urls[-1]
    owner, repo = url.split("/")[3], url.split("/")[4]
    exempt = {e.lower() for e in cfg("board", "exempt_repos") or []}
    bowner, proj = str(cfg("board", "owner") or ""), str(cfg("board", "project") or "")
    if ("%s/%s" % (owner, repo)).lower() in exempt or repo.lower() in exempt:
        return ctx("PostToolUse", "ISSUE %s: %s/%s is exempt from the project board ([board].exempt_repos). Do not add it to a board." % (url, owner, repo))
    if bowner and proj and owner.lower() == bowner.lower():
        cmds = "ITEM=$(gh project item-add %s --owner %s --url %s --format json --jq .id)" % (proj, bowner, url)
        pid, fid, opt = cfg("board", "project_id"), cfg("board", "status_field"), cfg("board", "default_option")
        if pid and fid and opt:
            cmds += "\ngh project item-edit --project-id %s --id \"$ITEM\" --field-id %s --single-select-option-id %s" % (pid, fid, opt)
        return ctx("PostToolUse", "ISSUE %s created. Issue creation is not done until the card is on the board. Run now:\n%s\n"
                   "If the add fails, say so explicitly." % (url, cmds))
    return ctx("PostToolUse", "ISSUE %s created under %s. Run `gh project list --owner %s` and add it to the single active project "
               "(ask the user if there is more than one)." % (url, owner, owner))


# ---------- main ----------
def main(argv):
    name, args = (argv[0] if argv else ""), argv[1:]
    if name == "notify":
        a = (args + ["", "", "", "none"])[:4]
        r = notify(a[0], a[1], a[2], a[3] or "none")
        if r:
            print(r)
        return
    if name == "late":
        return late(args)
    if name == "backup" and args[:1] == ["--prune"]:
        return backup_transcript(args, {})
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(data, dict):
        return
    table = {"bash": guard_bash, "commit": guard_commit, "gh": guard_gh, "worktree": guard_worktree, "files": guard_files,
             "artifact": artifact, "milestone": milestone, "prompt": prompt_router, "size": size_guard, "audit": audit_log,
             "post-issue": post_issue}
    if name in table:
        return table[name](data)
    if name == "hookd":
        return hookd(args[0] if args else "", data)
    if name == "ctx":
        return ctx_guard(args[0] if args else "PostToolBatch", data)
    if name == "backup":
        return backup_transcript(args, data)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as e:  # a broken hook must never wedge the session
        sys.stderr.write("hooklib %s error: %s\n" % (sys.argv[1] if len(sys.argv) > 1 else "?", e))
    sys.exit(0)
