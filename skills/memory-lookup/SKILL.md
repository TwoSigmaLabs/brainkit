---
name: memory-lookup
description: "Search the shared memory (brain) with memq before asking the user a fact or grepping memory dirs; use on 'do we have notes on…', 'how did we…', unknown infra/deploy/trap facts"
---

# memory-lookup

One command searches the shared brain and, when `[index].include_claude_memory` is on, every Claude auto-memory dir (`~/.claude/projects/*/memory`). Use it before asking the user a fact, and instead of grepping memory folders.

```bash
R="$HOME/.brainkit"; python3 "$R/scripts/memq" "<query>"
```
The brain folder is `python3 "$R/lib/brainkit_config.py" brain_path`.

## Reading results
Each line is `rank | score | tags | updated | description | path`. The description is usually enough to tell which note answers the question.
- Open the top 1–3 files with Read (or `memq show <path|name>`). Do not open more than that; refine the query instead.
- `[superseded]` marks archived notes. Prefer a live note; follow its `superseded_by` if it has one.
- Notes are leads, not facts. Re-check deploy revisions, PR state and branch heads before acting.
- No match: try other words (service name, host, repo, error text), drop filters, or add `-k 10`.

## Filters
- `--project X` and `--kind Y` are hard filters on tags, e.g. `--project api --kind trap`.
- `--status live` hides archived notes. `-k N` sets the result count. `--json` gives machine output.
- Synonyms expand automatically from `<brain>/index/synonyms.json` (for example db, ci, deploy); add your own there.

## Tag vocabulary
The closed list is `<brain>/index/vocab.json`. Families:
- `project:` your projects (seeded at `brainkit init`, extend the file as you go).
- `kind:` rule, trap, reference, checkpoint, incident, decision, log, fact.
- `topic:` infra, deploy, ci, security, memory, and whatever else you add.
- `status:` live, superseded.

## Writing a durable fact
Write it to `<brain>/facts/<topic>.md` or `<brain>/projects/<repo>.md` with frontmatter:

```yaml
---
name: short-kebab-slug
description: The fact itself, in the words someone would search for
tags: [project:x, kind:y, topic:z]
aliases: [nickname]
status: live
updated: YYYY-MM-DD
---
```

Re-read the file right before editing; other sessions write there too. Never write secret values; name the OS-store entry instead. Then run `python3 "$R/scripts/memq" index` so the next search finds it. `memq doctor` lists missing frontmatter, unknown tags, likely duplicates and broken links.
