---
name: safai
description: Pause a Codex session so a fresh Claude or Codex session continues it - distil into the shared brain (thread handoff, log, now.md line, resume pointer), verify anchors, then hand off "start a new session and use $safai-resume". Use on $safai, checkpoint, wind down, save state, resume later.
---

# safai (Codex): pause now, continue later

Codex variant of the Claude safai skill: same steps, same scripts. Codex has no hooks, so nothing injects the pointer; the next session reads `<brain>/checkpoints/LATEST/<cwd-slug>.json` itself (safai-resume step 1.2).
Codex context usage is not readable from disk. Never quote a `claude-ctx-*.json` value (another runtime).

Writes only to the shared brain (Claude and Codex both read it). Never to auto-memory.
Shell state does not survive between Bash calls. Start every call with
`R="$HOME/.brainkit"; B="$(python3 "$R/lib/brainkit_config.py" brain_path)"; CP="$R/scripts/checkpoint_pointer.py"`
and type the sid, sid8 and TID values literally from earlier output. Run the helpers from the
session's working folder (the `cwd` that session_key prints) or pass `--cwd <that folder>`, because the pointer is keyed to it.

Context zones: below 70% work freely. 70–80% finish the current step, start nothing big. Above 80% run safai now.

## 1. Who am I
```bash
"$R/scripts/session_key.sh"   # prints agent sid sid8 title pid cwd started ctx_used_pct
```
Quote `ctx_used_pct` only from this output. It reads this session's own file; an empty value means unknown, so never read another session's `claude-ctx-*.json`.

## 2. Stop cleanly, never wait
Finish or park the current edit: a saved file, a commit or a clearly marked TODO. Do NOT wait for Agents, Workflows, CI, deploys or `codex exec`. Record them instead:
```bash
"$R/scripts/running_work.sh"    # id · what · started · expected finish · check · re-attach · output
```
Add anything it cannot see (Monitors, jobs launched in another repo) from your own context.

## 3. Distil core (shared with close-session)
D1. **Thread.** One thread per deliverable: `<repo>--<topic>`. Reuse this session's thread when there is one (`"$CP" candidates --sid "$sid"`). Otherwise run `TID=$("$CP" thread-id --topic "<short topic>")`. A session that touched two deliverables writes two threads.
D2. **Supersede.** `"$CP" supersede --thread "$TID" --by "$sid8"`. It keeps another session's older handoff under `threads/$TID/history/`, marks it superseded, and retires its active pointers.
D3. **Handoff.** Re-read `$B/threads/$TID/handoff.md` if it exists, because other sessions write there too. Build it as `"$CP" scaffold --topic "<topic>"` output (frontmatter) followed by the template below. Write it with apply_patch or a heredoc. Fill `description` with one searchable line. Every number must come from a command run in this session or be marked "unverified".
D4. **Log.** Pipe 5–15 dated bullets (what happened, evidence, decisions) to `"$CP" log --thread "$TID"`. It writes `threads/$TID/log/<ts>_<sid8>.md`, append-only.
D5. **Durable facts.** Write a new fact, trap or rule to `$B/facts/<topic>.md` or `$B/projects/<repo>.md` with the frontmatter from the memory-lookup skill and tags from `$B/index/vocab.json`. Re-read the file right before editing and add only your own lines. Never write secret values; name the OS-store entry instead (see `$B/SECRETS-INDEX.md`).
D6. **Verify.** `"$R/scripts/verify_anchors.sh" "$B/threads/$TID/handoff.md"`. Exit 0 means pass. For each MISSING anchor, fix it, or add the word `unverified` to that line and say so. Exit 3 means gh was unreachable; report "anchors unverified: gh down". Do not say "saved" before this passes.
D7. **now.md.** `python3 "$R/scripts/brain_now.py" upsert --id "$TID" --title "<Title>" --state "<X of N done, one clause>" --next "<literal next action>" --handoff "threads/$TID/handoff.md"`. Never hand-edit now.md. Exit 2 means the thread cap (`[brain].max_threads`) is reached: show the list and ask which thread to close.

### Handoff template (body under the frontmatter)
~~~markdown
# <Title> — <YYYY-MM-DD HH:MM TZ>
## Resume in one line
<one sentence: where this stands and what to do next>
## Goal
<the user's goal, in their words>
## State: X of N done
- [x] <done item> — <anchor: PR/SHA/run/path>
- [ ] <open item> — <where it stopped>
## Decisions (+ why)
- <decision> — <why; do not relitigate>
## Next (literal)
1. <exact command or action>
## Verify first
```bash
<read-only commands the next session runs before acting: gh pr view N -R o/r, git -C <repo> log -1, …>
```
## Running jobs
| id | what | started | expected finish | how to check | how to re-attach | output |
## NEEDS-USER
- <decision/approval/manual command only the user can do>, or "none"
## Constraints / traps
- <corrections, things to avoid>
## Links
- <issues, PRs, docs, artifacts, tracker item ids, related brain notes>
~~~
Use absolute dates. Write anchors as `owner/repo#N`, `owner/repo@<sha>` (checked remotely; use it for commits you did not fetch), full paths and full run ids. A bare `#N` is resolved against the `repo:` field in the frontmatter.

## 4. Pointer
```bash
"$CP" write --thread "$TID" --summary "<one line>" --resume "<the resume one-liner>"
```
The pointer is written per session and per folder: `$B/checkpoints/LATEST/sid-<sid8>.json` is this session's own, so another session in the same folder cannot overwrite it. It also writes `$B/checkpoints/LATEST/<cwd-slug>.json`, plus the canonical repo's slug when cwd is a worktree, and appends to `checkpoints/INDEX.jsonl`. The next session (Claude or Codex) finds it by folder, so no paste is needed.

## 5. Tracker (checkpoint only)
Only if `python3 "$R/lib/brainkit_config.py" tracker.kind` is not `none`, and only when a meaningful chunk finished or the user asked: update your tracker here (find the item for this thread, add the resume one-liner as a comment). Change the status only when it really changed: `done` needs finished and verified work. If the tracker is unreachable, say "tracker not synced".

## 6. Rebuild
```bash
"$R/scripts/brain_rebuild.sh"    # INDEX.md, MEMORY.md brain blocks, memq index (locked, idempotent)
```

## 7. GSD
If `.planning/STATE.md` exists in the repo, also update its Session Continuity section.

## 8. Final message
Write three short lines: the thread id and handoff path, the result of verify_anchors (and the tracker, if synced), and the resume one-liner. End with:
`Start a new session in <cwd> and use $safai-resume (it reads <brain>/checkpoints/LATEST/<cwd-slug>.json).`
Checkpointing does not cancel a running task or mark incomplete work done.

## Rules
- Specific beats complete: anchors (paths, SHAs, PRs, run ids) over prose. Never invent state.
- Never wait on running work. Record how to re-attach.
- Never print or store secret values.
- Test helpers against a copy (`BRAIN_DIR=<copy>`), never the real brain.
