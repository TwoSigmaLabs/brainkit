# brainkit

Shared, searchable memory for Claude Code and Codex, so a fresh session picks up your work where the last one stopped.

## Quick install

```bash
git clone https://github.com/TwoSigmaLabs/brainkit ~/.brainkit
bash ~/.brainkit/install.sh
brainkit doctor
```

Or in one line: `curl -fsSL https://raw.githubusercontent.com/TwoSigmaLabs/brainkit/main/install.sh | bash`.

The installer asks one question (where your brain folder goes, default `~/brain`) and asks before it edits `settings.json`, `CLAUDE.md` or `AGENTS.md`. It prints every step and backs up anything it changes.

**Scripted installs must pass `--yes`** (for example `bash ~/.brainkit/install.sh --brain ~/brain --yes`). Without a terminal and without `--yes`, install sets up the brain and links but refuses to edit agent config: it prints the preview and exits 3.

## What you get

- **A brain folder.** Plain markdown in a private git repo: `now.md` lists live threads, `threads/<repo>--<topic>/handoff.md` holds resume points, `facts/` and `projects/` hold durable knowledge. It opens in Obsidian or any editor.
- **memq search.** BM25 full-text search with tags and synonyms over the brain (and, optionally, Claude's auto-memory). Agents run it before asking you a fact.
- **The session loop.** `/safai` saves a verified handoff and a resume pointer. You `/clear`. `/safai-resume` continues with no re-explaining. It never waits for running jobs; it records how to re-attach to them.
- **`/close-session`.** Stops for the day: distils every thread, rebuilds the index, asks one question about loose ends, backs up the brain.
- **Guard hooks.** Deterministic checks before risky tool calls: no `.env*` writes, no secret-looking content in files, no direct pushes to protected branches, optional issue references on commits, a context-window warning that suggests `/safai`, and a denial log.
- **A secrets shim.** `brainkit secret set NAME` stores a value in the macOS Keychain (or libsecret on Linux). Agents use it inside one command and never see it in a file.
- **Artifact capture.** Pages you publish from Claude get a copy in the brain.
- **Codex parity.** The same skills and an `AGENTS.md` block for Codex, reading the same brain.

## Also in the box

- **Issue skills.** `gh-quick-issue` and `gh-plan-tasks`; board ids come from `brainkit.toml`.
- **Model routing.** `<brain>/routing.md` is the table, `brainkit routing-report` judges each session's subagents against it.
- **Agents.** `worker-sonnet` and `task-runner`.
- **Machine helpers.** `brainkit prune-worktrees | gate-slot | test-slots | gh-wait`.
- **Working rules.** `<brain>/feedback.md`, seeded on first init.

Plugins worth adding: [docs/recommended-setup.md](docs/recommended-setup.md).

## Two-minute tour

```bash
# 1. In any repo, start Claude Code and work as usual. Agents search memory first:
brainkit memq "how do we deploy the api"

# 2. Context getting full, or switching tasks? In Claude Code:
/safai            # writes threads/<repo>--<topic>/handoff.md + a resume pointer
/clear
/safai-resume     # finds that handoff, verifies it, carries on with its Next action

# 3. End of day:
/close-session    # distil, rebuild index, one question about leftovers, backup

# 4. Give the brain a private remote once, then backups push to it:
git -C ~/brain remote add origin git@github.com:<you>/brain.git
brainkit backup
```

Store a credential once, then use it without it ever landing in a transcript:

```bash
brainkit secret set OPENAI_API_KEY              # hidden prompt
eval "$(brainkit secret env OPENAI_API_KEY)" && ./run-eval.sh
```

## Commands

| command | does |
|---|---|
| `brainkit install [--brain PATH] [--no-codex] [--yes] [--dry-run]` | set everything up; safe to re-run; `--yes` is required when there is no terminal (else exit 3) |
| `brainkit init PATH` | create or top up a brain folder from the templates (never overwrites) |
| `brainkit doctor` | check every piece, print ok / missing / warn and the config in use |
| `brainkit update` | `git pull` the kit, then re-run install |
| `brainkit uninstall` | remove links, hooks and snippets; the brain is always kept |
| `brainkit config [get KEY]` | show the merged config, or one value |
| `brainkit memq "<query>"` | search memory (`index`, `doctor`, `show` subcommands too) |
| `brainkit now upsert/close/list` | edit `now.md` one keyed line at a time, safely across sessions |
| `brainkit checkpoint ...` | resume pointers and handoff bookkeeping (used by the skills) |
| `brainkit verify-anchors <handoff.md>` | check every PR, SHA, run id and path in a handoff |
| `brainkit rebuild` | regenerate derived files and the search index |
| `brainkit backup [--dry-run]` | commit and push the brain (secret scan, 5 MB guard, never force) |
| `brainkit secret get/set/env/rm/list/check` | the secrets shim |
| `brainkit running-work`, `open-items`, `session-key` | what is still running, what is left open, which session this is |

## Configuration

One file: `~/.config/brainkit/brainkit.toml` (or the path in `BRAINKIT_CONFIG`). Install writes it once from [`brainkit.toml.example`](brainkit.toml.example); after that it is yours. Secrets never go in it.

| key | default | meaning |
|---|---|---|
| `brain.path` | `~/brain` | the brain folder |
| `brain.hub` | `""` | optional folder whose subfolders are your repos; enables the repo map and multi-repo scans |
| `brain.max_threads` | `30` | cap on live threads in `now.md` |
| `git.protected_branches` | `main, master, develop, release/*` | hooks refuse direct pushes to these |
| `git.allowed_owners` | `[]` | GitHub owners agents may write to with `gh`; empty means no check |
| `git.require_issue_ref` | `false` | commit messages must contain `#N` or `[no-issue: ...]` |
| `git.backup_remote` | `origin` | where `brainkit backup` pushes |
| `tracker.kind` | `none` | `none` or `custom` |
| `board.*` | off | optional GitHub Projects board for new issues |
| `secrets.keychain_service` | `brainkit` | Keychain service name (libsecret attribute on Linux) |
| `notify.*` | desktop on | desktop notifications, quiet hours, optional phone push topic name |
| `context.warn_pct` / `critical_pct` | `70` / `80` | context-window warning thresholds |
| `codex.enabled` | `true` | link Codex skills and the `AGENTS.md` block |
| `index.include_claude_memory` | `true` | memq also searches `~/.claude/projects/*/memory/` |

## How it works

```
~/.brainkit/                  the kit (this repo)
  brainkit.py                 CLI; ~/.local/bin/brainkit links here
  lib/brainkit_config.py      the one config loader every script and hook uses
  scripts/                    memq, brain_now.py, checkpoint_pointer.py, verify_anchors.sh, brain_backup.sh, secret, ...
  hooks/                      guard and lifecycle hooks (merged into ~/.claude/settings.json)
  skills/                     safai, safai-resume, close-session, memory-lookup (linked into ~/.claude/skills/)
  skills-codex/               Codex versions (linked into ~/.codex/skills/)
  templates/                  brain skeleton, CLAUDE.md and AGENTS.md snippets, settings fragment
~/brain/                      your memory (a separate private git repo)
  now.md  README.md  SECRETS-INDEX.md
  threads/<repo>--<topic>/handoff.md   log/   history/
  checkpoints/LATEST/*.json   facts/   projects/   archive/YYYY-MM/   index/
~/.config/brainkit/brainkit.toml       your settings
```

What runs when:

- **Session start:** a hook injects the resume pointer for this session or folder, so `/safai-resume` knows what to load.
- **Before a tool call:** guard hooks check Bash commands, file writes, commits and `gh` writes. A denial explains itself and is logged.
- **While you work:** the context hook warns at the configured thresholds and suggests `/safai`.
- **On `/safai`:** the skill writes the handoff, verifies its anchors, updates `now.md`, and writes the pointer.
- **On `/close-session`:** the same distil step for every thread, then `brainkit rebuild`, one question about leftovers, and `brainkit backup`.

Install edits only these files, each with a timestamped backup under `~/.brainkit/backups/`: `~/.claude/settings.json` (hooks appended next to yours), `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md` (one block between `<!-- brainkit:begin -->` and `<!-- brainkit:end -->`). Everything else is a symlink or a new file.

## Update and uninstall

```bash
brainkit update                 # git pull + install --yes
brainkit uninstall              # removes skills links, hooks, snippets, the PATH link
```

Uninstall removes only hook entries that point into the kit, restores settings keys it changed, and leaves your own hooks, `statusLine` and text alone. It never deletes the brain or your config. Delete `~/.brainkit` yourself to remove the code.

## Requirements

- macOS or Linux, `git`, Python 3.11 or newer (standard library only), bash.
- Claude Code and/or Codex CLI.
- Optional: `gh` (anchor checks and open PRs), `gitleaks` (stronger backup scan), `secret-tool` on Linux.

## Privacy and security

- **Local only.** No telemetry, no network calls except `git` and `gh` commands you can see, and the optional ntfy phone push.
- **Your brain is your private repo.** Nothing in it ever goes into this kit. `brainkit backup` pushes only to the remote you set, with explicit pathspecs, a secret scan, a 5 MB file cap and a plain push (never force).
- **Secrets stay in the OS store.** `brainkit secret set` reads from a hidden prompt or stdin, so values never appear in argv, shell history, files or the config. On Linux without libsecret it falls back to `0600` files under `~/.config/brainkit/secrets/`, which is plain text on disk; install `secret-tool` if that matters to you.
- **Hooks are deterministic pattern checks.** They are a safety net, not a sandbox: commands built from variables or `eval` can slip past. Claude's auto-mode permission classifier still applies on top and may still ask you.
- See [SECURITY.md](SECURITY.md) to report a problem.

## Codex notes

- Codex reads the same brain. Install links `skills-codex/*` into `~/.codex/skills/` and adds a block to `~/.codex/AGENTS.md` when `~/.codex` exists. Re-run `brainkit install` after installing Codex.
- Codex does not run brainkit's hooks. Its safety comes from Codex's own sandbox and approval settings.
- Session ids come from `CODEX_THREAD_ID`, or the newest Codex rollout file for the current folder.

## FAQ

**Many sessions share one folder. Do they overwrite each other's resume point?**
No. Each session writes its own pointer (`checkpoints/LATEST/sid-<id>.json`), which survives `/clear`. The per-folder pointer is trusted only when one live thread uses that folder; with more, resume shows a pick list.

**I already have a `~/.claude/CLAUDE.md`.**
It is kept. brainkit appends one block between markers and replaces only that block on re-install. Uninstall removes only the block.

**Does it change my permissions?**
No. It adds hooks and a documentation snippet. Permissions are a separate, optional guide in [docs/permissions.md](docs/permissions.md).

**I already have a skill called `safai` (or one of the others).**
Install moves it to `~/.brainkit/backups/<timestamp>/` before linking, and says so.

**Where is the brain?**
`brainkit config get brain.path`.

## Roadmap

- Install through the Claude Code plugin marketplace as well (the `plugin/` and marketplace manifests are the start of that).
- Windows is not planned.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Run `bash tests/test_install.sh` and `bash tests/test_scripts.sh` before sending a change; both use a throwaway `HOME`.

## License

MIT. See [LICENSE](LICENSE).
