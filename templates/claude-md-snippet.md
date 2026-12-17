## Shared memory (brainkit)
- Shared memory lives in `{{BRAIN}}`: `now.md` (live threads), `threads/<repo>--<topic>/handoff.md` (resume points), `facts/`, `projects/`. Map: `{{BRAIN}}/README.md`.
- Before asking me a fact, or grepping memory folders, search: `brainkit memq "<query>"`. Use the memory-lookup skill for this.
- To pause mid-work: run /safai, then I run /clear, then /safai-resume picks the thread up with no re-explaining. /safai never waits for running jobs; it records how to re-attach.
- To stop for the day: run /close-session. After a milestone (merged PR, verified deploy, finished migration) run /close-session --milestone.
- Durable facts go into `facts/` or `projects/` with frontmatter (`name`, `description`, `tags` from `index/vocab.json`, `status`), then `brainkit memq index`.
- Standing working rules are in `{{BRAIN}}/feedback.md`; read them at the start of multi-step work. Model choice per task is in `{{BRAIN}}/routing.md`.
- Secrets: never echo, log or commit a value, and never write `.env*` files. I store a secret once with `brainkit secret set NAME`; record the name in `{{BRAIN}}/SECRETS-INDEX.md`; use it as `eval "$(brainkit secret env NAME)" && <command>`. Check the index before asking me for a credential.
- If a hook or permission denies an action, do not retry it reworded. Say what was blocked and what I can run myself.
