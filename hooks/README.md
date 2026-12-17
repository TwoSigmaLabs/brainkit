# brainkit hooks

Claude Code hooks for the shared-memory loop, plus a set of safety guards.

Every `*.sh` file is a three-line bash wrapper (`set -euo pipefail`) that execs `python3 -I hooklib.py <hook>`. All the logic is in `hooklib.py`:
- It uses only the standard library, so it never needs `jq`.
- It works on Python 3.9 and later, on macOS and Linux.
- Each wrapper finds `hooklib.py` next to itself, so no user path is hard-coded.

Wiring lives in `templates/settings-fragment.json`. The installer replaces `__BRAINKIT_ROOT__` with the kit root and merges the fragment into `~/.claude/settings.json`.

Every hook exits 0 and never uses exit 2. A hook that crashes writes one line to stderr and lets the tool call through, so it cannot wedge a session.

## What each hook does

| Script | Event (matcher / `if`) | What it does | Config it reads | Default |
|---|---|---|---|---|
| `hookd.sh start` | SessionStart | After `/clear` or `/compact`, injects the resume pointer. This session's `checkpoints/LATEST/sid-<sid8>.json` comes first. The folder pointer is used only when at most one live thread uses the folder; otherwise the hook lists the live threads. As a last resort it uses the newest `safai_checkpoint_*.md` in Claude auto-memory. On `startup` with no config file it prints one "run brainkit init" hint per session. | `[brain].path`, `[index].include_claude_memory` | on |
| `hookd.sh prompt\|stop\|end` | UserPromptSubmit, Stop, SessionEnd | Keeps per-session state (status, task, title, turn start) in `~/.brainkit/state/sessions/<sid>.json`. A turn of 10 minutes or more sends a "DONE" notification. SessionEnd deletes the state. | — | on |
| `hookd.sh notify` | Notification | Sends needs-input notifications. When the user is away it re-checks after 5 minutes and pushes to the phone if the prompt is still unanswered. "Away" means there is no `~/.brainkit/state/present` file, or it is quiet hours. | `[notify]` | on |
| `hookd.sh denied` | PermissionDenied | Appends `{ts,sid,cwd,tool,input,reason}` to `~/.brainkit/logs/denials.jsonl` and sends a notification. | — | on |
| `hookd.sh stopfail` | StopFailure | Notifies when a turn ends on an API error such as a rate limit or overload. | — | on |
| `hookd.sh artifact` | PostToolUse `Artifact` | Copies each published claude.ai Artifact page into `<brain>/artifacts/<slug>/`. It writes `meta.json` and adds a line to `INDEX.md`. | `[hooks].artifact_capture` | on |
| `notify.sh` | called by the hooks above | Desktop banner via terminal-notifier, then osascript, on macOS, or notify-send on Linux. Optional ntfy push. Dedupes per session and category, and plays no sound in quiet hours. The ntfy topic is read from the OS store and never logged. | `[notify].desktop`, `quiet_hours`, `ntfy_keychain_account`, `ntfy_server`, `[secrets].keychain_service` | desktop on; phone only if the secret exists |
| `guard-bash.sh` | PreToolUse Bash | Denies recursive force-delete of the root or home folder, force-push to a protected branch, and piping a download into a shell. Also denies destructive SQL sent through a database client and shell writes to `.env*`. Asks before a hard reset on a protected branch. | `[git].protected_branches` (globs) | on |
| `guard-commit.sh` | PreToolUse `Bash(git commit *)`, `Bash(git -C *)` | Checks for an issue reference (`#123`, `/issues/123` or `[no-issue: …]`), but only when that rule is on. Runs gitleaks on staged files when it is installed. Can suggest `/simplify` on staged code. | `[git].require_issue_ref`, `[git].simplify_hint` | issue rule off, hint off, gitleaks on when present |
| `guard-gh.sh` | PreToolUse `Bash(gh *)` | Denies gh writes to an owner outside the allowlist, but only when an allowlist is set. Always denies writes to template repos. | `[git].allowed_owners` | owner check off (empty list) |
| `post-issue.sh` | PostToolUse `Bash(gh issue create *)` | Replies with the exact `gh project item-add` and `item-edit` commands for your board. Repos on the exempt list are told to stay off the board. Issues from other owners get a `gh project list` hint. | `[board].*` | off |
| `guard-worktree.sh` | PreToolUse `Bash(git worktree add *)`, `Bash(git -C *)` | Enforces sibling worktrees named `../<repo>-<slug>-wt`. Asks when the command runs from the hub root, and denies nested worktrees. | `[brain].hub` | off while `hub = ""` |
| `guard-files.sh` | PreToolUse Edit/Write/MultiEdit/NotebookEdit | Denies edits to `.env*` files (including `.env.example`) and to key or credential files. Also denies new content that looks like a secret. Values that say test, dummy, example or placeholder pass. | — | on |
| `size-guard.sh` | PostToolUse `Edit/Write(**/MEMORY.md)`, `(**/now.md)` | Warns when the always-loaded files pass their size budget. | `[hooks].memory_max_bytes`, `memory_max_lines`, `now_max_bytes` | on |
| `milestone.sh` | PostToolUse Bash (`gh pr merge`, `gcloud run services update-traffic`) and `mcp__.*` | After a milestone command, or after the tracker MCP sets an item to `done`, it says "run /close-session --milestone". It fires at most once per 15 minutes per session. | `[hooks].milestone_commands`, `[tracker].kind`, `[tracker].mcp_name` | on |
| `prompt-router.sh` | UserPromptSubmit | Spots an explicit permission and reminds the agent to scope it. Close phrases get "Run /close-session". When a tracker is configured, checkpoint phrases get a tracker-sync nudge. | `[tracker].kind` | on; tracker nudge off |
| `ctx-guard.sh` | PostToolBatch | Reads the statusline bridge `claude-ctx-<sid>.json` from `$CTX_BRIDGE_DIR`, `$TMPDIR` or `/tmp`. Warns at the warning threshold and goes critical at the critical one. Sends one notification at critical. **With no bridge file it does nothing.** A plugin cannot set `statusLine`, so the bridge has to come from your statusline. | `[context].warn_pct`, `critical_pct` | on, inert without a bridge |
| `audit-log.sh` | PostToolUse Bash (async) | Appends redacted commands to `~/.brainkit/logs/command-audit.jsonl`. Tokens, passwords, bearer values, URI credentials and key prefixes are masked. Rotates at 20 MB and keeps 10 gzipped generations. | `[hooks].audit_log` | **off** |
| `backup-transcript.sh` | PreCompact, SessionEnd (async) | Gzips the transcript into `~/.brainkit/transcript-backups/`. `--prune` is manual only. It deletes backups older than 30 days, then the oldest ones until the folder is under 2 GB. | `[hooks].backup_transcript` | **off** |

Each hook also has an on/off switch in `[hooks]`. The keys are:
- `guard_bash`, `guard_commit`, `guard_gh`, `guard_worktree`, `guard_files`
- `size_guard`, `milestone`, `prompt_router`, `ctx_guard`
- `artifact_capture`, `post_issue`, `audit_log`, `backup_transcript`

The guards are a safety net, not a sandbox. guard-bash does not see through `eval`, a command held in a variable, or SQL run from a file.

## Claude Code version

These hooks are verified on Claude Code **2.1.293**. The minimum version for each event was not checked, because no changelog was available offline. Treat the per-event minimums as unverified. Older versions ignore events they do not know, so nothing breaks.
- **Long-standing events:** `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Notification`, `Stop`, `PreCompact` and `SessionEnd`.
- **Recent additions:** `PostToolBatch` (ctx-guard), `PermissionDenied` (denial log), `StopFailure` (API-error notification), the per-hook `if` filters and `async: true`.
- **If `PostToolBatch` is missing,** wire `ctx-guard.sh PostToolUse` under PostToolUse instead. The script takes the event name as its argument.

## Files and state

| Path | What |
|---|---|
| `~/.config/brainkit/brainkit.toml` (or `$BRAINKIT_CONFIG`) | config |
| `~/.brainkit/state/` (or `$BRAINKIT_HOME/state`) | per-session state, dedupe marks, context levels, gh template cache |
| `~/.brainkit/logs/` | `notify.log`, `denials.jsonl`, `artifacts.jsonl`, `command-audit.jsonl` |
| `<brain>/artifacts/` | captured Artifact pages |
| `~/.brainkit/state/present` | optional "user is here" flag, see below |

Tests and power users can override these environment variables:
- **Paths:** `BRAINKIT_CONFIG`, `BRAINKIT_HOME`, `BRAIN_DIR`, `HUB_DIR`, `CLAUDE_HOME`, `CLAUDE_PROJECTS_DIR`, `CTX_BRIDGE_DIR`.
- **Notifications:** `NOTIFY_DRY=1` prints instead of sending. `NOTIFY_HOUR` fakes the clock hour. `BRAINKIT_PLATFORM` fakes the OS.
- **Timers:** `HOOKD_LATE_SECS` and `HOOKD_LONG_SECS`.

## Config loading (contract with `lib/brainkit_config.py`)

`hooklib.py` imports `cfg()` from `<kit>/lib/brainkit_config.py`, or from `~/.brainkit/lib/`. It deep-merges the returned dict over its own defaults.

If that module is missing or fails to import, hooklib reads the same toml itself. An import fails, for example, on Python older than 3.11, which has no `tomllib`. The fallback tries `tomllib`, then `tomli`, then a small built-in parser for a subset of TOML. `BRAINKIT_OWN_LOADER=1` forces the built-in loader.

The skills rely on this contract:
- `python3 lib/brainkit_config.py brain_path` prints the expanded brain path on one line.
- `python3 lib/brainkit_config.py <section.key>` prints one value.
- The kit root is reachable as `~/.brainkit`, with `lib/` and `scripts/` under it.

## Presence flag

Nothing creates `~/.brainkit/state/present` by default, so you count as away and phone pushes are sent if an ntfy topic is stored. Create the file yourself to stop them.

## Tests

```bash
bash tests/hooks/run-tests.sh                                       # every fixture in tests/hooks/fixtures/
BRAINKIT_TEST_PYTHON=/usr/bin/python3 bash tests/hooks/run-tests.sh  # same, on another interpreter
```

The runner builds a sandbox: a temp HOME, a temp brain, a temp hub of git repos and a temp `brainkit.toml`. It stubs gh, security, secret-tool, curl, osascript, afplay and notify-send.

The hooks run with a `jq` that always fails, which proves they do not need it. The runner and the fixture checks do need `jq`, as a dev-only dependency.
