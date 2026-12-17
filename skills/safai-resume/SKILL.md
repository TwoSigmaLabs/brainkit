---
name: safai-resume
description: >-
  Continue work that safai or close-session saved in the shared brain: find the right thread
  handoff (injected pointer, this folder's pointer, or a ranked pick list), verify it, re-attach
  running jobs, and carry on with its Next action. Use on /safai-resume, "resume", "continue where
  we left off", "pick up where we stopped", or a fresh session right after /clear that followed
  safai. Takes an optional thread name.
---

# safai-resume: continue a saved thread

Shell state does not survive between Bash calls. Start every call with
`R="$HOME/.brainkit"; B="$(python3 "$R/lib/brainkit_config.py" brain_path)"; CP="$R/scripts/checkpoint_pointer.py"`.
Run from the session's working folder. Pointers are keyed per session (`sid-<sid8>.json`) and per folder (`<cwd-slug>.json`).

## 1. Find the handoff (never guess silently)
1. If the context has a `Resume pointer (this session): <file>` or `Resume pointer: <file>` line (injected by the brainkit SessionStart hook after /clear or /compact) and the user gave no name, read that JSON file. If it instead says `Several live threads in this folder:`, skip to the pick list in step 3.
2. Otherwise run `"$CP" show --json [--name "<arg>"]`. Order: the name, then this session's pointer (`sid-<sid8>.json`), then the folder pointer (`<cwd-slug>.json`, then the canonical repo's slug for a worktree) but only when at most one live thread matches this folder. Exit code 2 means several live threads share the folder, so use the pick list.
3. When there is no active pointer, or the user named a thread, rank the candidates:
   ```bash
   "$R/scripts/session_key.sh"                                  # sid / sid8 of this session
   "$CP" candidates --sid "<sid>" [--name "<arg>"]               # name > this session's pointer > folder pointer (only if unambiguous) > same repo+branch > open in repo by updated
   ```
   - One clear winner (an explicit name match, this session's pointer, or an unambiguous folder pointer): take it. Never take the folder pointer when several live threads share the folder; another session may have written it.
   - Several close candidates: ask once with AskUserQuestion (2–4 options: thread · updated · description).
   - None: say so, show `python3 "$R/scripts/brain_now.py" list`, and ask which thread. Do not invent one.
4. A pointer whose status is `resumed` or `superseded` is history. Rank again instead of using it.

## 2. Load context
- Read the whole handoff (`threads/<id>/handoff.md`), the newest file in `threads/<id>/log/`, and every brain note listed under Links.
- Run `python3 "$R/scripts/brain_now.py" list` and find this thread's line.
- Run `python3 "$R/scripts/memq" "<topic>"` when the handoff names facts you need and does not spell them out.
- Treat Decisions as settled and Constraints as rules.

## 3. Verify before acting
- Run every command under **Verify first**, read-only. Then run `"$R/scripts/verify_anchors.sh" <handoff>` to catch moved branches and closed PRs.
- Re-attach to the jobs in the **Running jobs** table. Do not restart them.
  - Workflow: read its journal for done/total. Same session: TaskOutput. Killed or after a restart: `Workflow({scriptPath, resumeFromRunId:"wf_…"})`. Completed agents are cached.
  - GitHub run: `gh run watch <id> -R <o/r> --exit-status` in the background, or `gh run view`.
  - Agent or background shell from the old session: read its output path. The process does not carry over.
  - `codex exec`: check `ps -p <pid>`, then read its output file.
- Run `"$R/scripts/running_work.sh"` to see what is live now.
- When reality differs from the handoff (merged, closed, failed, finished), believe reality and update the State list before going on.

## 4. Status line
Post one line: `<Title>: X of N done · next: <Next item 1>`, with numbers from the State list after verification.

## 5. Continue or ask once
Continue with the literal **Next** action unless one of these is true. If one is true, ask a single question.
- The next action is outward-facing (merge, deploy, traffic switch, message, issue on someone else's repo, push to a protected branch).
- The handoff is stale: `updated` is more than 48 h ago.
- The handoff's `cwd`/`git_root` differs from this session's folder, or the branch differs.
- Verification contradicted the handoff in a way that changes the plan.
- Something is listed under NEEDS-USER and blocks the next step.

## 6. Mark it consumed
```bash
"$CP" mark-resumed --by "<sid8>" --thread "<id>"
```
This sets the pointer status to resumed and the handoff status to `resumed-by <sid8>`. A later safai or close-session writes a fresh handoff and pointer.

## 7. Log
```bash
printf -- '- %s resumed by %s; verify: <ok|differences>; next: <action>\n' "$(date '+%F %R')" "<sid8>" | "$CP" log --thread "<id>"
```

## Rules
- Do not re-interview the user about anything the handoff answers.
- Do not restart finished or running work. Re-attach to it.
- Never quote context % from another session's `claude-ctx-*.json`.
- Older safai checkpoints in Claude auto-memory (`safai_checkpoint_*.md`) are legacy. Use one only when nothing exists in the brain, and say so.
