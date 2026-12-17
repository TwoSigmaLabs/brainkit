#!/usr/bin/env python3
"""brainkit - shared memory for Claude Code and Codex sessions.

  brainkit install [--brain PATH] [--no-codex] [--yes] [--dry-run]
  brainkit init PATH                 create (or top up) a brain folder from the templates
  brainkit doctor                    check every installed piece; prints ok / missing / warn
  brainkit update                    git pull this kit, then re-run install --yes
  brainkit uninstall [--keep-brain]  remove links, hooks and snippets (the brain is always kept)
  brainkit config [get KEY]          show the config file in use, or one value

Tools (pass-through to scripts/):
  memq, now, checkpoint, rebuild, build-index, backup, secret, verify-anchors,
  running-work, open-items, session-key

Everything is idempotent: re-running install changes nothing that is already in place.
"""
import copy
import datetime as _dt
import difflib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit("brainkit needs Python 3.11 or newer")

ROOT = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(ROOT / "lib"))
import brainkit_config as bc  # noqa: E402

HOME = Path.home()
KIT_HOME = HOME / ".brainkit"
CLAUDE = HOME / ".claude"
CODEX = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
LOCAL_BIN = HOME / ".local" / "bin"
RECORD = Path(os.environ.get("BRAINKIT_RECORD") or HOME / ".config" / "brainkit" / "installed.json")
SKILLS = ["safai", "safai-resume", "close-session", "memory-lookup", "gh-quick-issue", "gh-plan-tasks"]
AGENTS = ["worker-sonnet.md", "task-runner.md"]
BEGIN, END = "<!-- brainkit:begin -->", "<!-- brainkit:end -->"
PLACEHOLDER = "{{BRAINKIT_DIR}}"
PLACEHOLDERS = ("__BRAINKIT_ROOT__", PLACEHOLDER)  # hooks fragment uses the first
TOOLS = {
    "memq": "memq", "now": "brain_now.py", "checkpoint": "checkpoint_pointer.py",
    "rebuild": "brain_rebuild.sh", "build-index": "build_index.py", "backup": "brain_backup.sh",
    "secret": "secret", "verify-anchors": "verify_anchors.sh", "running-work": "running_work.sh",
    "open-items": "open_items.sh", "session-key": "session_key.sh",
    "routing-report": "routing-report", "prune-worktrees": "prune-worktrees", "gate-slot": "gate-slot.sh",
    "test-slots": "test-slots", "gh-wait": "gh-wait.sh",
}
TS = _dt.datetime.now().strftime("%Y%m%dT%H%M%S")
DRY = False
REFUSED = []  # agent-config edits skipped because there was no TTY and no --yes


# ------------------------------------------------------------------ helpers
def step(status, what, detail=""):
    print(f"  {status:<8} {what}" + (f"  ({detail})" if detail else ""))


def backup_dir():
    d = KIT_HOME / "backups" / TS
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_text(path, text, mode=None):
    if DRY:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    if mode:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def load_record():
    try:
        return json.loads(RECORD.read_text())
    except Exception:
        return {}


def save_record(rec):
    write_text(RECORD, json.dumps(rec, indent=1, sort_keys=True) + "\n")


def is_our_link(p, target):
    return p.is_symlink() and os.path.realpath(p) == os.path.realpath(target)


def link(dst, target, label):
    """Symlink dst -> target. A foreign file/link at dst is moved to ~/.brainkit/backups/<ts>/."""
    if is_our_link(dst, target):
        step("ok", label, f"{dst} already linked")
        return
    if DRY:
        step("would", label, f"link {dst} -> {target}")
        return
    if dst.is_symlink() or dst.exists():
        b = backup_dir() / dst.name
        shutil.move(str(dst), str(b))
        step("backup", f"existing {dst}", f"moved to {b}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, dst)
    step("linked", label, f"{dst} -> {target}")


def unlink_ours(dst, label, roots):
    if dst.is_symlink() and any(os.path.realpath(dst).startswith(os.path.realpath(r) + os.sep)
                                or os.path.realpath(dst) == os.path.realpath(r) for r in roots):
        if not DRY:
            dst.unlink()
        step("removed", label, str(dst))
    elif dst.exists() or dst.is_symlink():
        step("kept", label, f"{dst} is not a brainkit link")


def git_ok(*args, cwd):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)


def ask(prompt, default, yes):
    if yes or not sys.stdin.isatty():
        return default
    v = input(f"{prompt} [{default}]: ").strip()
    return v or default


def may_edit(what, yes):
    """Agent config (settings.json, CLAUDE.md, AGENTS.md) is edited only with --yes or a yes at a TTY.
    Without a TTY and without --yes the edit is refused (install then exits 3)."""
    if yes:
        return True
    if not sys.stdin.isatty():
        REFUSED.append(what)
        step("refused", what, "no terminal to confirm and no --yes; preview above, nothing written")
        return False
    if input(f"Apply this change to {what}? [Y/n]: ").strip().lower() in ("", "y", "yes"):
        return True
    step("skip", what, "declined")
    return False


def as_dict(v, where):
    if isinstance(v, dict):
        return v
    if v is not None:
        step("warn", where, f"expected an object, found {type(v).__name__}; treating it as empty")
    return {}


# ------------------------------------------------------------------ config
def write_config(brain, codex_enabled):
    p = bc.config_path()
    if p.exists():
        cur = bc.expand(bc.cfg(reload=True)["brain"]["path"])
        note = "" if os.path.realpath(cur) == os.path.realpath(bc.expand(brain)) else \
            f"keeps [brain].path = {cur}; edit the file to change it"
        step("ok", "config", f"{p} exists" + (f"; {note}" if note else ""))
        return
    text = (ROOT / "brainkit.toml.example").read_text()
    home = str(HOME)
    shown = brain if not str(brain).startswith(home + os.sep) else "~" + str(brain)[len(home):]
    text = text.replace('path = "~/brain"', f'path = "{shown}"', 1)
    if not codex_enabled:
        text = text.replace("[codex]\nenabled = true", "[codex]\nenabled = false", 1)
    write_text(p, text)
    step("wrote" if not DRY else "would", "config", str(p))
    bc.cfg(reload=True)


# ------------------------------------------------------------------ brain
def init_brain(path):
    brain = Path(bc.expand(str(path))).resolve()
    tpl = ROOT / "templates" / "brain"
    created = 0
    for src in sorted(tpl.rglob("*")):
        if src.is_dir():
            continue
        dst = brain / src.relative_to(tpl)
        if dst.exists():
            continue
        created += 1
        if not DRY:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    step("ok" if not created else ("would" if DRY else "created"), "brain folder",
         f"{brain}: {created} template file(s) added, existing files untouched")
    if DRY:
        return brain
    inside = git_ok("rev-parse", "--show-toplevel", cwd=brain)
    if inside.returncode != 0:
        git_ok("init", "-q", cwd=brain)
        ident = []
        if not git_ok("config", "user.email", cwd=brain).stdout.strip():
            ident = ["-c", "user.name=brainkit", "-c", "user.email=brainkit@localhost"]
        files = [str(p.relative_to(brain)) for p in brain.rglob("*") if p.is_file() and ".git" not in p.parts]
        subprocess.run(["git", "-C", str(brain), "add", "--", *files], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(brain), *ident, "commit", "-q", "-m", "brain: initial layout from brainkit"],
                       check=True, capture_output=True)
        step("created", "brain git repo", "git init + first commit; add a PRIVATE remote: "
             f"git -C {brain} remote add origin <url>")
    else:
        top = inside.stdout.strip()
        has_remote = bool(git_ok("remote", cwd=brain).stdout.strip())
        step("ok", "brain git repo", f"inside {top}" + ("" if has_remote else "; no remote yet (backup stays local)"))
    return brain


# ------------------------------------------------------------------ settings.json hooks
def subst(obj, root):
    if isinstance(obj, str):
        for ph in PLACEHOLDERS:
            obj = obj.replace(ph, str(root))
        return obj
    if isinstance(obj, list):
        return [subst(x, root) for x in obj]
    if isinstance(obj, dict):
        return {k: subst(v, root) for k, v in obj.items()}
    return obj


def group_is_ours(group, roots):
    text = json.dumps(group)
    return any(str(r) in text for r in roots)


def strip_our_hooks(settings, roots):
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    n = 0
    for ev in list(hooks):
        groups = hooks[ev] if isinstance(hooks[ev], list) else []
        keep = [g for g in groups if not group_is_ours(g, roots)]
        n += len(groups) - len(keep)
        if keep:
            hooks[ev] = keep
        else:
            del hooks[ev]
    if not hooks:
        settings.pop("hooks", None)
    return n


def leaves(d, prefix=()):
    for k, v in d.items():
        if isinstance(v, dict) and v:
            yield from leaves(v, prefix + (k,))
        else:
            yield prefix + (k,), v


def get_path(d, path):
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return False, None
        d = d[k]
    return True, d


def set_path(d, path, v):
    for k in path[:-1]:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    d[path[-1]] = v


def del_path(d, path):
    stack = []
    for k in path[:-1]:
        if not isinstance(d.get(k), dict):
            return
        stack.append((d, k))
        d = d[k]
    d.pop(path[-1], None)
    for parent, k in reversed(stack):  # drop dicts we emptied
        if parent[k] == {}:
            del parent[k]


def show_diff(path, before, after):
    diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        f"{path} (before)", f"{path} (after)", n=1))
    print(diff if diff else "  (no changes)")
    return bool(diff)


def install_hooks(yes, rec):
    frag_f = ROOT / "templates" / "settings-fragment.json"
    if not frag_f.is_file():
        step("skip", "hooks", f"{frag_f} not found in this kit")
        return
    frag = subst(json.loads(frag_f.read_text()), ROOT)
    settings_f = CLAUDE / "settings.json"
    before = settings_f.read_text() if settings_f.exists() else "{}\n"
    try:
        data = json.loads(before)
    except json.JSONDecodeError as e:
        step("ERROR", "hooks", f"{settings_f} is not valid JSON ({e}); fix it, then re-run")
        return
    if not isinstance(data, dict):
        step("ERROR", "hooks", f"{settings_f} is not a JSON object; fix it, then re-run")
        return
    frag = as_dict(frag, "settings fragment")
    if "hooks" in data and not isinstance(data["hooks"], dict):
        data["hooks"] = as_dict(data["hooks"], "settings.json hooks")  # warns; old value is in the backup
    for ev in list(data.get("hooks", {})):
        if not isinstance(data["hooks"][ev], list):
            step("warn", f"settings.json hooks.{ev}", "expected a list; treating it as empty")
            data["hooks"][ev] = []
    roots = set(rec.get("roots", [])) | {str(ROOT)}
    strip_our_hooks(data, roots)
    merged = as_dict(rec.get("merged"), "install record")
    want_hooks = as_dict(as_dict(frag.get("replace"), "fragment replace").get("hooks"), "fragment hooks")
    for path, val in leaves(as_dict(frag.get("merge"), "fragment merge")):
        key = ".".join(path)
        had, old = get_path(data, path)
        if key not in merged:
            merged[key] = {"had": had, "old": copy.deepcopy(old)} if not (had and old == val) else {"had": True, "old": val, "preexisting": True}
        set_path(data, path, copy.deepcopy(val))
    for ev, groups in want_hooks.items():
        if isinstance(groups, list):
            data.setdefault("hooks", {}).setdefault(ev, []).extend(copy.deepcopy(groups))
    after = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if after == before or json.loads(after) == json.loads(before):
        step("ok", "hooks", f"{settings_f} already has the brainkit hooks")
        rec["merged"] = merged
        return
    print(f"  settings.json change preview ({settings_f}):")
    show_diff(settings_f, before, after)
    if DRY:
        step("would", "hooks", "dry run: settings.json not written")
        return
    if not may_edit("settings.json", yes):
        return
    if settings_f.exists():
        b = backup_dir() / "settings.json"
        shutil.copy2(settings_f, b)
        step("backup", "settings.json", str(b))
    write_text(settings_f, after)
    rec["merged"] = merged
    n = sum(len(g) for g in want_hooks.values() if isinstance(g, list))
    step("merged", "hooks", f"{n} hook group(s) into {settings_f}")


def uninstall_hooks(rec):
    settings_f = CLAUDE / "settings.json"
    if not settings_f.exists():
        step("ok", "hooks", "no settings.json")
        return
    before = settings_f.read_text()
    try:
        data = json.loads(before)
    except json.JSONDecodeError:
        step("ERROR", "hooks", f"{settings_f} is not valid JSON; remove brainkit entries by hand")
        return
    if not isinstance(data, dict):
        step("ERROR", "hooks", f"{settings_f} is not a JSON object; nothing removed")
        return
    roots = set(rec.get("roots", [])) | {str(ROOT)}
    n = strip_our_hooks(data, roots)
    for key, info in as_dict(rec.get("merged"), "install record").items():
        if not isinstance(info, dict) or info.get("preexisting"):
            continue
        path = tuple(key.split("."))
        if info.get("had"):
            set_path(data, path, info.get("old"))
        else:
            del_path(data, path)
    after = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if json.loads(after) == json.loads(before):
        step("ok", "hooks", "none of ours in settings.json")
        return
    if not DRY:
        shutil.copy2(settings_f, backup_dir() / "settings.json")
        write_text(settings_f, after)
    step("removed", "hooks", f"{n} hook group(s) and merged keys from {settings_f}")


# ------------------------------------------------------------------ marker blocks
def render_snippet(name):
    t = (ROOT / "templates" / name).read_text()
    return subst(t.replace("{{BRAIN}}", str(bc.brain_path())), ROOT).rstrip("\n")


def put_block(path, body, label, yes=True):
    old = path.read_text() if path.exists() else ""
    block = f"{BEGIN}\n{body}\n{END}"
    if BEGIN in old and END in old:
        a, b = old.index(BEGIN), old.index(END) + len(END)
        new = old[:a] + block + old[b:]
    else:
        new = (old.rstrip("\n") + "\n\n" if old.strip() else "") + block + "\n"
    if new == old:
        step("ok", label, f"{path} block up to date")
        return
    if DRY:
        step("would", label, f"{path} (between brainkit markers)")
        return
    if not may_edit(path.name, yes):
        print("\n".join("    + " + ln for ln in block.splitlines()))
        return
    if path.exists():
        shutil.copy2(path, backup_dir() / path.name)
    write_text(path, new)
    step("would" if DRY else "updated", label, f"{path} (between brainkit markers)")


def drop_block(path, label):
    if not path.exists():
        return
    old = path.read_text()
    if BEGIN not in old or END not in old:
        step("ok", label, f"no brainkit block in {path}")
        return
    a, b = old.index(BEGIN), old.index(END) + len(END)
    new = (old[:a].rstrip("\n") + "\n" + old[b:].lstrip("\n")).strip("\n")
    new = new + "\n" if new else ""
    if not DRY:
        shutil.copy2(path, backup_dir() / path.name)
    write_text(path, new)
    step("removed", label, f"block from {path}")


# ------------------------------------------------------------------ commands
def codex_skill_dirs():
    d = ROOT / "skills-codex"
    return sorted(p for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def cmd_install(a):
    global DRY
    DRY = a.dry_run
    print(f"brainkit install from {ROOT}" + ("  [dry run]" if DRY else ""))
    for tool in ("git", "python3"):
        step("ok" if shutil.which(tool) else "missing", f"requires {tool}")
    rec = load_record()
    roots = set(rec.get("roots", [])) | {str(ROOT)}
    rec["roots"] = sorted(roots)

    cfg_exists = bc.config_path().exists()
    brain = a.brain or (bc.cfg(reload=True)["brain"]["path"] if cfg_exists else
                        ask("Brain folder (your shared memory; a private git repo)", "~/brain", a.yes))
    codex_on = not a.no_codex
    write_config(brain, codex_on)
    if DRY and not cfg_exists:  # nothing was written; preview with the chosen brain
        os.environ["BRAIN_DIR"] = bc.expand(brain)
        bc.cfg(reload=True)
    init_brain(bc.brain_path())

    if os.path.realpath(KIT_HOME) != os.path.realpath(ROOT):
        # skills and hooks call $HOME/.brainkit/{scripts,lib}/...
        link(KIT_HOME / "scripts", ROOT / "scripts", "scripts link")
        link(KIT_HOME / "lib", ROOT / "lib", "lib link")
    else:
        step("ok", "scripts", f"kit lives at {KIT_HOME}")
    link(LOCAL_BIN / "brainkit", ROOT / "brainkit.py", "brainkit on PATH")
    if str(LOCAL_BIN) not in os.environ.get("PATH", "").split(os.pathsep):
        step("hint", "PATH", f'add {LOCAL_BIN} to PATH: echo \'export PATH="$HOME/.local/bin:$PATH"\' >> ~/.zshrc (or ~/.bashrc)')

    for name in SKILLS:
        src = ROOT / "skills" / name
        if src.is_dir():
            link(CLAUDE / "skills" / name, src, f"skill {name}")
        else:
            step("skip", f"skill {name}", f"{src} not in this kit")
    for name in AGENTS:
        link(CLAUDE / "agents" / name, ROOT / "agents" / name, f"agent {name}")
    install_hooks(a.yes, rec)
    put_block(CLAUDE / "CLAUDE.md", render_snippet("claude-md-snippet.md"), "CLAUDE.md snippet", a.yes)

    codex_enabled = codex_on and bool(bc.cfg()["codex"].get("enabled", True))
    if not codex_enabled:
        step("skip", "codex", "disabled (--no-codex or [codex].enabled = false)")
    elif not CODEX.is_dir():
        step("skip", "codex", f"{CODEX} not found (install Codex, then re-run)")
    else:
        for d in codex_skill_dirs():
            link(CODEX / "skills" / d.name, d, f"codex skill {d.name}")
        put_block(CODEX / "AGENTS.md", render_snippet("agents-md-snippet.md"), "AGENTS.md snippet", a.yes)

    rec.update(kit=str(ROOT), brain=str(bc.brain_path()), installed=TS)
    if not DRY:
        save_record(rec)
    if REFUSED:
        print(f"not finished: refused to edit {', '.join(REFUSED)} without a terminal. "
              "Re-run with --yes to apply (scripted installs must pass --yes).")
        return 3
    print("done. Next: open a new Claude Code session; try `brainkit doctor` and `brainkit memq index`.")
    return 0


def cmd_init(a):
    global DRY
    DRY = False
    if not bc.config_path().exists():
        write_config(a.path, True)
    os.environ["BRAIN_DIR"] = bc.expand(a.path)
    bc.cfg(reload=True)
    init_brain(a.path)
    return 0


def cmd_uninstall(a):
    global DRY
    DRY = a.dry_run
    rec = load_record()
    roots = set(rec.get("roots", [])) | {str(ROOT)}
    print("brainkit uninstall" + ("  [dry run]" if DRY else ""))
    for name in SKILLS:
        unlink_ours(CLAUDE / "skills" / name, f"skill {name}", roots)
    for name in AGENTS:
        unlink_ours(CLAUDE / "agents" / name, f"agent {name}", roots)
    uninstall_hooks(rec)
    drop_block(CLAUDE / "CLAUDE.md", "CLAUDE.md snippet")
    if (CODEX / "skills").is_dir():
        for p in sorted((CODEX / "skills").iterdir()):
            if p.is_symlink():
                unlink_ours(p, f"codex skill {p.name}", roots)
    drop_block(CODEX / "AGENTS.md", "AGENTS.md snippet")
    unlink_ours(LOCAL_BIN / "brainkit", "brainkit on PATH", roots)
    unlink_ours(KIT_HOME / "scripts", "scripts link", roots)
    unlink_ours(KIT_HOME / "lib", "lib link", roots)
    if RECORD.exists() and not DRY:
        RECORD.unlink()
    step("kept", "brain", f"{bc.brain_path()} (never deleted by brainkit)")
    step("kept", "config", f"{bc.config_path()} (delete it yourself if you want)")
    if os.path.realpath(KIT_HOME) == os.path.realpath(ROOT):
        step("kept", "kit", f"{ROOT} (rm -rf it to remove the code)")
    return 0


def status_line(ok, what, detail="", level="missing"):
    step("ok" if ok else level, what, detail)
    return ok or level != "missing"


def cmd_doctor(a):
    good = True
    c = bc.cfg(reload=True)
    print(f"brainkit doctor  (kit {ROOT})")
    good &= status_line(sys.version_info >= (3, 11), "python >= 3.11", sys.version.split()[0])
    good &= status_line(bool(shutil.which("git")), "git")
    cp = bc.config_path()
    status_line(cp.exists(), "config", str(cp) if cp.exists() else f"{cp} (defaults in use)", "warn")
    brain = bc.brain_path()
    good &= status_line(brain.is_dir(), "brain folder", str(brain))
    for f in ("now.md", "README.md", "threads/README.md", "checkpoints/README.md", "index/vocab.json"):
        good &= status_line((brain / f).exists(), f"brain contract {f}")
    r = git_ok("rev-parse", "--show-toplevel", cwd=brain) if brain.is_dir() else None
    status_line(bool(r and r.returncode == 0), "brain is a git repo", "", "warn")
    if r and r.returncode == 0:
        rem = c["git"].get("backup_remote", "origin")
        status_line(git_ok("remote", "get-url", rem, cwd=brain).returncode == 0, f"brain remote '{rem}'",
                    "backup stays local until you add one", "warn")
    status_line((brain / "index" / "memory-index.jsonl").exists(), "memq index", "run: brainkit memq index", "warn")
    if os.path.realpath(KIT_HOME) != os.path.realpath(ROOT):
        good &= status_line(is_our_link(KIT_HOME / "scripts", ROOT / "scripts"), "scripts link", str(KIT_HOME / "scripts"))
        good &= status_line(is_our_link(KIT_HOME / "lib", ROOT / "lib"), "lib link", str(KIT_HOME / "lib"))
    good &= status_line(is_our_link(LOCAL_BIN / "brainkit", ROOT / "brainkit.py"), "brainkit on PATH", str(LOCAL_BIN / "brainkit"))
    status_line(str(LOCAL_BIN) in os.environ.get("PATH", "").split(os.pathsep), f"{LOCAL_BIN} in PATH", "", "warn")
    for name in SKILLS:
        src = ROOT / "skills" / name
        if src.is_dir():
            good &= status_line(is_our_link(CLAUDE / "skills" / name, src), f"skill {name}")
    for name in AGENTS:
        good &= status_line(is_our_link(CLAUDE / "agents" / name, ROOT / "agents" / name), f"agent {name}")
    sf = CLAUDE / "settings.json"
    frag_f = ROOT / "templates" / "settings-fragment.json"
    if frag_f.is_file():
        try:
            data = json.loads(sf.read_text()) if sf.exists() else {}
        except json.JSONDecodeError:
            data = {}
            good &= status_line(False, "settings.json parses")
        frag = as_dict(subst(json.loads(frag_f.read_text()), ROOT), "settings fragment")
        want = as_dict(as_dict(frag.get("replace"), "fragment replace").get("hooks"), "fragment hooks")
        have = as_dict(data.get("hooks") if isinstance(data, dict) else None, "settings.json hooks")
        for ev, groups in want.items():
            groups = groups if isinstance(groups, list) else []
            cur = have.get(ev) if isinstance(have.get(ev), list) else []
            n_ours = sum(1 for g in cur if group_is_ours(g, [ROOT]))
            good &= status_line(n_ours >= len(groups), f"hook {ev}", f"{n_ours}/{len(groups)} group(s)")
        missing_files = []
        for ev, groups in want.items():
            for g in groups if isinstance(groups, list) else []:
                for h in (g.get("hooks") if isinstance(g, dict) else None) or []:
                    if not isinstance(h, dict):
                        continue
                    for tok in str(h.get("command", "")).replace('"', " ").split():
                        if tok.startswith(str(ROOT)) and not Path(tok).exists():
                            missing_files.append(tok)
        good &= status_line(not missing_files, "hook scripts exist", ", ".join(sorted(set(missing_files)))[:200])
    md = CLAUDE / "CLAUDE.md"
    good &= status_line(md.exists() and BEGIN in md.read_text(), "CLAUDE.md snippet", str(md))
    if c["codex"].get("enabled", True) and CODEX.is_dir():
        for d in codex_skill_dirs():
            good &= status_line(is_our_link(CODEX / "skills" / d.name, d), f"codex skill {d.name}")
        ag = CODEX / "AGENTS.md"
        good &= status_line(ag.exists() and BEGIN in ag.read_text(), "AGENTS.md snippet", str(ag))
    else:
        step("skip", "codex", "disabled or ~/.codex missing")
    print(f"config in use: {cp}{'' if cp.exists() else ' (missing: defaults)'}")
    for sec, vals in c.items():
        print(f"  [{sec}] " + ", ".join(f"{k}={v!r}" for k, v in vals.items()))
    print("doctor: all good" if good else "doctor: something is missing (see lines above); re-run `brainkit install`")
    return 0 if good else 1


def cmd_update(a):
    if (ROOT / ".git").exists():
        r = subprocess.run(["git", "-C", str(ROOT), "pull", "--ff-only", "-q"])
        if r.returncode != 0:
            print("brainkit update: git pull failed; fix the kit checkout, then re-run", file=sys.stderr)
            return r.returncode
    os.execv(sys.executable, [sys.executable, str(ROOT / "brainkit.py"), "install", "--yes"])


def cmd_config(a):
    p = bc.config_path()
    if a.rest and a.rest[0] == "get" and len(a.rest) == 2:
        v = bc.get(a.rest[1])
        if v is None:
            return 1
        print(json.dumps(v) if isinstance(v, (list, dict, bool)) else v)
        return 0
    print(f"# {p}{'' if p.exists() else ' (missing: showing defaults)'}")
    print(json.dumps(bc.cfg(), indent=1))
    return 0


def run_tool(name, args):
    script = ROOT / "scripts" / TOOLS[name]
    py = script.suffix == ".py" or name in ("memq", "routing-report")
    cmd = [sys.executable, str(script)] if py else ["bash", str(script)]
    os.execvp(cmd[0], cmd + args)


def main(argv):
    if argv and argv[0] in TOOLS:
        run_tool(argv[0], argv[1:])
    import argparse
    ap = argparse.ArgumentParser(prog="brainkit", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("install")
    p.add_argument("--brain")
    p.add_argument("--no-codex", action="store_true")
    p.add_argument("--yes", "-y", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p = sp.add_parser("init")
    p.add_argument("path")
    sp.add_parser("doctor")
    sp.add_parser("update")
    p = sp.add_parser("uninstall")
    p.add_argument("--keep-brain", action="store_true", help="default; the brain is never deleted")
    p.add_argument("--yes", "-y", action="store_true", help="accepted for scripts; uninstall never prompts")
    p.add_argument("--dry-run", action="store_true")
    p = sp.add_parser("config")
    p.add_argument("rest", nargs="*")
    a = ap.parse_args(argv)
    return {"install": cmd_install, "init": cmd_init, "doctor": cmd_doctor, "update": cmd_update,
            "uninstall": cmd_uninstall, "config": cmd_config}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
