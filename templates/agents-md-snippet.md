## Shared memory (brainkit)
- Shared memory lives in `{{BRAIN}}`: `now.md` (live threads), `threads/<repo>--<topic>/handoff.md` (resume points), `facts/`, `projects/`. It is shared with Claude Code sessions.
- Before asking a fact, search: `brainkit memq "<query>"` (or `python3 {{BRAINKIT_DIR}}/scripts/memq "<query>"`).
- Resume: `brainkit checkpoint show` (or `candidates`) prints the handoff to continue; read it, verify it, carry on with its Next action. Skills: safai (pause), safai-resume (continue), close-session (stop for today).
- Never edit `now.md` or pointers by hand: use `brainkit now upsert|close` and `brainkit checkpoint write|mark-resumed`.
- Verify every PR, SHA, run id and path before writing it into a handoff: `brainkit verify-anchors <handoff.md>`.
- Secrets: never echo, log or commit a value; never write `.env*` files. Use `eval "$(brainkit secret env NAME)" && <command>`; names are listed in `{{BRAIN}}/SECRETS-INDEX.md`.
