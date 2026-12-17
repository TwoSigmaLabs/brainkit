---
name: brain-readme
description: Map of the brain folder - now.md, threads/, checkpoints/, facts/, projects/, archive/, index/ - and the rules for writing memories so agents find them
tags: [project:memory, kind:reference, topic:memory]
status: live
---
# Brain

Shared memory for every agent session you run (Claude Code and Codex). Plain markdown, made by
brainkit. Keep it in a **private** git repo; `brainkit backup` commits and pushes it.

| Path | Purpose |
|---|---|
| `now.md` | Live threads only, one line each, each linking its handoff. Edit with `brainkit now`. |
| `threads/<repo>--<topic>/handoff.md` | Resume point for one live thread. See `threads/README.md`. |
| `checkpoints/LATEST/` | Resume pointers written by /safai, read by /safai-resume. See `checkpoints/README.md`. |
| `facts/` | Durable cross-repo facts (infra, deploy, CI, traps). One topic per file. |
| `projects/<repo>.md` | Per-repo knowledge: architecture, rules, traps, open items, shipped history. |
| `archive/YYYY-MM/` | Superseded notes (`status: superseded`). Never deleted. Indexed at lower rank. |
| `index/` | memq search index, `vocab.json` (closed tag list), `synonyms.json`. See `index/README.md`. |
| `routing.md` | Which model and effort each kind of task runs on. |
| `feedback.md` | Standing working rules for agents. |
| `needs-user.md` | Open asks left by archived threads. |
| `SECRETS-INDEX.md` | Where each secret lives. Names only, never values. |
| `personal/` | Optional. Not indexed and git-ignored. |

## Rules

- Search first: `brainkit memq "<query>"` before asking the human a fact.
- Every live file starts with frontmatter: `name`, `description`, `tags` (from `index/vocab.json`), optional `aliases`, `status` (live or superseded), `updated`.
- The description line matters most for search: state the fact itself, in the words someone would search for.
- Durable facts go in `facts/` or `projects/`, not in dated logs.
- Never write a secret value anywhere in this folder.
- Link notes with `[[wikilinks]]` if you use Obsidian; `memq doctor` reports broken ones.
