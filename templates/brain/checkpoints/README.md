---
name: checkpoints-readme
description: How resume pointers work - checkpoints/LATEST/sid-<sid8>.json (per session) and <cwd-slug>.json (per folder) written by safai/close-session, read by safai-resume and the SessionStart hook
tags: [project:memory, kind:reference, topic:memory]
status: live
---
# checkpoints/: resume pointers

`LATEST/<cwd-slug>.json` points a folder to the thread handoff it should resume. The cwd-slug is the absolute path with every character outside `[A-Za-z0-9]` turned into `-`, so `/home/me/code/api` becomes `-home-me-code-api`. A worktree also writes the canonical repo's slug (`git rev-parse --git-common-dir`), so a fresh session in either folder finds it.

```json
{"thread": "api--login-fix", "handoff": "<abs path>/threads/api--login-fix/handoff.md",
 "summary": "one line", "resume_one_liner": "...", "session_id": "<uuid>", "cwd": "<abs>",
 "branch": "fix/login", "written": "2026-01-01T12:00:00+00:00", "status": "active"}
```

- **Per session: `LATEST/sid-<sid8>.json`** holds the same JSON plus `cwd_slug`. `/clear` keeps the session id, so this is the pointer a session finds after clearing. Several sessions can share one folder without overwriting each other.
- **Shared-folder rule:** the `<cwd-slug>.json` pointer is the last writer's, so it is trusted only when at most one live thread has that cwd or git_root. With two or more, `show` exits 2 and lists the threads, and resume offers a pick list. Lookup order: name, this session's `sid-<sid8>.json`, unambiguous folder pointer, canonical repo slug, pick list.
- **status** is `active` when written, `resumed` after safai-resume, `superseded` when another session writes the same thread, `done` when the thread is archived.
- **INDEX.jsonl** is an append-only log of every write and resume event. Never edit lines in it.
- **Writers** go only through `brainkit checkpoint` (`write`, `mark-resumed`, `supersede`, `archive`), which uses tmp+rename and the lock `.locks/checkpoints.lock`.
