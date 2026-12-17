# brainkit skills

Four skills make up the memory loop:
- **Claude Code versions** live in `skills/`. The installer symlinks them into `~/.claude/skills/`.
- **Codex versions** live in `skills-codex/` and are linked into `~/.codex/skills/`. Codex has no hooks, so these ask their questions as numbered lists in chat and read the resume pointer themselves.

| Skill | Use it for | What it writes |
|---|---|---|
| `safai` | Pausing mid-work before `/clear`, or on a context warning. | A thread handoff, a log entry, a now.md line, resume pointers for the session and the folder, and a rebuilt index. |
| `safai-resume` | The first step after `/clear`, or "continue where we left off". | It marks the pointer and handoff as resumed and appends a log line. |
| `close-session` | Stopping for today. With `--milestone`, a quick save after a merge or deploy. | Everything safai writes, for every thread. It also archives finished threads, condenses old ones, triages leftovers, syncs the tracker if one is set, backs up the brain and prints a verification table. |
| `memory-lookup` | Searching the brain with `memq` before asking the user a fact. | Durable fact notes, and only when asked. |

## How they find things

Every shell step starts with this line:

```bash
R="$HOME/.brainkit"; B="$(python3 "$R/lib/brainkit_config.py" brain_path)"; CP="$R/scripts/checkpoint_pointer.py"
```

The skills call these kit scripts:
- `session_key.sh`, `running_work.sh`, `checkpoint_pointer.py`
- `verify_anchors.sh`, `brain_now.py`, `brain_rebuild.sh`
- `open_items.sh`, `memq`, and `brain_backup.sh` (optional)

## Config keys the skills read

| Key | Effect | Default |
|---|---|---|
| `[brain].path` | Where the brain lives. | `~/brain` |
| `[brain].max_threads` | Caps the threads in now.md. `brain_now.py` exits 2 when the cap is reached. | 30 |
| `[tracker].kind` | With `none`, every tracker step is skipped. Any other value makes safai and close-session say "update your tracker here". | `none` |
| `[board].enabled`, with `owner`, `project`, `project_id`, `status_field`, `default_option` and `exempt_repos` | close-session's "create issue" step puts the new issue on your board. In Claude the post-issue hook supplies the commands. In Codex the skill reads the keys itself. | off |
| `[context].warn_pct` / `critical_pct` | The context zones safai describes. The ctx-guard hook enforces them. | 70 / 80 |
| `[index].include_claude_memory` | memq also searches `~/.claude/projects/*/memory`. | on |

## Conventions

- **Threads:** one thread per deliverable, named `<repo>--<topic>`, with `threads/<id>/handoff.md` and a `log/` folder.
- **Approvals:** a handoff has a `NEEDS-USER` section for approvals only the user can give.
- **Pointers:** they are written per session (`checkpoints/LATEST/sid-<sid8>.json`) and per folder (`<cwd-slug>.json`). Resume prefers the session pointer. It never takes a folder pointer when several live threads share the folder.
- **Secrets:** no skill prints or stores secret values. Notes name the OS-store entry instead.
