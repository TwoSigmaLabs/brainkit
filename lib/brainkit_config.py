"""brainkit shared config loader (stdlib only, Python 3.11+).

  from brainkit_config import cfg, brain_path, hub_path, expand

Config file: ~/.config/brainkit/brainkit.toml, or the path in $BRAINKIT_CONFIG.
A missing file is fine: every key has a default. Env overrides (tests and power users):
BRAIN_DIR -> [brain].path, HUB_DIR -> [brain].hub.
"""
import copy
import os
import sys
from pathlib import Path

DEFAULTS = {
    "brain": {"path": "~/brain", "hub": "", "max_threads": 30},
    "git": {
        "protected_branches": ["main", "master", "develop", "release/*"],
        "allowed_owners": [],
        "require_issue_ref": False,
        "backup_remote": "origin",
    },
    "tracker": {"kind": "none"},
    "board": {"enabled": False, "owner": "", "project": 0, "status_field": "",
              "default_option": "", "exempt_repos": []},
    "secrets": {"keychain_service": "brainkit"},
    "notify": {"desktop": True, "ntfy_keychain_account": "ntfy-topic",
               "quiet_hours": ["23:00", "08:00"]},
    "context": {"warn_pct": 70, "critical_pct": 80},
    "codex": {"enabled": True},
    "index": {"include_claude_memory": True},
}

_CACHE = {}


def config_path():
    return Path(os.environ.get("BRAINKIT_CONFIG") or "~/.config/brainkit/brainkit.toml").expanduser()


def expand(s):
    """~ and $VARS expanded; '' stays ''."""
    return os.path.expandvars(os.path.expanduser(str(s))) if s else ""


def _merge(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = v
    return dst


def _load_toml(path):
    """tomllib (3.11+) -> tomli -> the kit's subset parser, so the system Python 3.9 on macOS works."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        import tomllib
        return tomllib.loads(text)
    except ImportError:
        pass
    try:
        import tomli  # type: ignore
        return tomli.loads(text)
    except ImportError:
        pass
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
    from hooklib import mini_toml  # ponytail: subset TOML (tables, scalars, arrays, inline tables)
    return mini_toml(text)


def cfg(reload=False):
    p = config_path()
    key = str(p)
    if reload or key not in _CACHE:
        data = copy.deepcopy(DEFAULTS)
        if p.is_file():
            _merge(data, _load_toml(p))
        if os.environ.get("BRAIN_DIR"):
            data["brain"]["path"] = os.environ["BRAIN_DIR"]
        if os.environ.get("HUB_DIR"):
            data["brain"]["hub"] = os.environ["HUB_DIR"]
        _CACHE[key] = data
    return _CACHE[key]


def brain_path():
    return Path(expand(cfg()["brain"]["path"])).resolve()


def hub_path():
    """Path of the hub folder, or None when [brain].hub is empty (hub features off)."""
    h = cfg()["brain"].get("hub") or ""
    return Path(expand(h)).resolve() if h else None


def get(dotted, default=None):
    d = cfg()
    for part in dotted.split("."):
        if not isinstance(d, dict) or part not in d:
            return default
        d = d[part]
    return d


if __name__ == "__main__":
    # python3 brainkit_config.py brain_path        -> expanded brain path, one line
    # python3 brainkit_config.py get section.key   -> value; lists/dicts as JSON, bools true/false
    # python3 brainkit_config.py section.key       -> value; lists space-joined (handy in bash)
    # python3 brainkit_config.py                   -> whole merged config as JSON
    import json
    import sys
    args = sys.argv[1:]
    if args == ["brain_path"]:
        print(brain_path())
    elif len(args) == 2 and args[0] == "get":
        v = get(args[1])
        print(json.dumps(v) if isinstance(v, (list, dict, bool)) else ("" if v is None else v))
    elif len(args) == 1:
        v = get(args[0])
        print(" ".join(map(str, v)) if isinstance(v, list) else str(v).lower() if isinstance(v, bool) else ("" if v is None else v))
    else:
        print(json.dumps(cfg(), indent=1))
