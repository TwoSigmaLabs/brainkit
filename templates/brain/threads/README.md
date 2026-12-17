---
name: threads-readme
description: How threads work - one folder per live work thread (<repo>--<topic>) with handoff.md as the resume point; now.md lists the live ones
tags: [project:memory, kind:rule, topic:memory]
aliases: [handoff, resume point, thread id]
status: live
---
# threads/

- One folder per thread, named `<repo-id>--<topic>`. repo-id = the canonical repo's directory name, lowercased; worktrees map to their canonical repo; outside a repo it is the folder name (or `hub` for the configured hub). Helper: `brainkit checkpoint thread-id|scaffold|candidates`.
- Layout: `handoff.md` (current resume point), `log/<YYYY-MM-DDTHHMMSS>_<sid8>.md` (per-session logs), `history/<ts>_<sid8>.md` (superseded handoffs).
- handoff frontmatter: name, description, tags, status (`live` | `superseded` | `resumed-by <sid8>` | `done`), updated, repo (owner/repo), cwd, git_root, branch, session_id, topic, supersedes.
- `handoff.md` sections, in order: Resume in one line · Goal · State (X of N done) · Decisions and why · Open + Next · Anchors · Verify first · Running jobs · Constraints and traps · Links · NEEDS-USER (actions only the human can take).
- Every PR, SHA, run id and path in a handoff is checked with `brainkit verify-anchors <handoff.md>` before the skill says "saved".
- `now.md` holds one line per live thread: `- <!-- t:<id> --> **Title** — state; next: action → threads/<id>/handoff.md (date)`.
- When a thread closes: add a "shipped" line to `projects/<repo>.md`, archive the handoff (`brainkit checkpoint archive --thread <id>`), and drop its now.md line (`brainkit now close --id <id>`).
