---
name: index-readme
description: How memq search works - what is indexed, ranking, vocab.json closed tags, synonyms.json, and the memq index/doctor/show commands
tags: [project:memory, kind:reference, topic:memory]
status: live
---
# index/: memory search

```bash
brainkit memq "<query>" [--project X] [--kind Y] [--status live|all] [-k 5] [--json]
```

| file | what | in git |
|---|---|---|
| `memory-index.jsonl` | one line per memory: id, name, desc, tags, aliases, status, updated, path. Source of truth. | yes |
| `memory-index.sqlite` | FTS5 cache. Rebuilt from scratch when missing. | no |
| `vocab.json` | closed tag vocabulary: `project:` `kind:` `topic:` `status:`. Add your own projects. | yes |
| `synonyms.json` | query-time OR-expansion, e.g. `db -> database, postgres`. Edit freely. | yes |

Indexed: every `*.md` in the brain except `personal/`, `index/` and dot-dirs; `archive/` counts as superseded and ranks lower. With `[index].include_claude_memory = true` it also indexes `~/.claude/projects/*/memory/*.md`.

Ranking: BM25 over name x10, description x8, tags x6, aliases x6, first 1 KB of body x0.2; synonym-only terms count x0.4. `--project` and `--kind` are hard filters.

Commands: `memq index` (incremental), `memq index --full`, `memq doctor` (missing frontmatter, unknown tags, likely duplicates, broken links; report only), `memq show <path|id|name>`. `brainkit rebuild` runs the whole derived-file rebuild.
