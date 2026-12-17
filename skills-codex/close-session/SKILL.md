---
name: close-session
description: Stop for today with a clean state (Codex) - record running work, distil every thread into the shared brain, archive finished threads, rebuild indexes, ask one numbered question about leftovers, update the tracker if configured, back up the brain, print a verification table. Use on $close-session, wrap up, stop for today, end of day. --milestone = distil + rebuild + backup, no questions.
---

# close-session (Codex): stop for today

Codex variant of the Claude close-session skill: same steps, same scripts. Codex has no hooks: nothing injects the pointer or the milestone reminder, and no post-issue hook replies. Run `--milestone` yourself after a PR merge, a verified deploy or a migration.

Shell state does not survive between Bash calls. Start every call with
`R="$HOME/.brainkit"; B="$(python3 "$R/lib/brainkit_config.py" brain_path)"; CP="$R/scripts/checkpoint_pointer.py"`.
Run from the session's working folder. Get `sid`, `sid8` and `started` once from `"$R/scripts/session_key.sh"`, then type them literally.

**`--milestone`** runs steps 2, 4 and 7 only, asks no questions, and ends with one line: thread · verify result · backup result.

## 1. Running work (never wait)
```bash
"$R/scripts/running_work.sh"
```
Every row goes into the Running jobs table of its thread's handoff. Do not stop, kill or wait for anything. A job that is still running keeps its thread open.

## 2. Distil (safai's core, D1–D7)
Read the Codex safai skill (`~/.codex/skills/safai/SKILL.md`) § "3. Distil core" and run D1–D7 for **every** thread this session worked on: thread, supersede, handoff, log, durable facts, verify_anchors, now.md upsert. Then write each thread's pointer (safai § 4). It is written per session (`sid-<sid8>.json`) and per folder (`<cwd-slug>.json`), so pass `--sid` of the session that owns each thread when you write for several.
A thread is finished when all of its State items are done and verified, nothing of it is running, and nothing is left under NEEDS-USER. For each finished thread:
- Add a dated "shipped" line to `$B/projects/<repo>.md`: what shipped, PR/SHA, and where it is deployed. Re-read the file first and add only your line.
- Set the handoff `status: done` with `"$CP" set-fm <handoff> status=done`, then run `"$CP" archive --thread <id>`. It moves the file to `$B/archive/YYYY-MM/`, leaves a stub, and never deletes.
- Run `python3 "$R/scripts/brain_now.py" close --id <id>`.

## 3. Condense
```bash
"$CP" condense --days 7 --since "<started>" --dry-run   # look first
"$CP" condense --days 7 --since "<started>"
"$CP" stale --days 14     # open threads nobody touched for 14+ days
```
Every thread `stale` prints goes into step 5's ONE question as "distil + archive / keep live". For "distil + archive": write `$B/archive/YYYY-MM/thread-digests/<id>.md` (outcome, durable learnings merged into facts/ or projects/, open asks appended to `$B/needs-user.md`), then `"$CP" archive --thread <id> --status archived`, `brain_now.py close --id <id>`, and move the folder to `$B/archive/YYYY-MM/threads/<id>`. Never archive without the digest.
This archives handoffs whose status is done and that are older than 7 days. It skips files another session touched in the last 2 h or since this session started, and never deletes. When a fact note is replaced by a newer one, set `status: superseded` and `superseded_by: <new note>` with `"$CP" set-fm`.

## 4. Rebuild
```bash
"$R/scripts/brain_rebuild.sh"   # INDEX.md, MEMORY.md brain blocks, memq index
"$R/scripts/prune-worktrees"   # dry run: lists merged worktrees (needs [brain].hub). Put SAFE rows in step 5's question; run with --apply only if the user says yes
```

## 5. Leftovers: ONE question
```bash
"$R/scripts/open_items.sh"      # since this session started; --all for everything
```
Ask once in chat: a numbered list of the items, each with "do now / create issue / leave in now.md / drop". The user answers like `1 issue, 2-5 leave, 6 drop`. Group by kind when the list is long. Then do what was chosen:
- **do now**: only safe local steps (commit on a feature branch, push without force). Anything outward-facing (merge, deploy, message) still needs its own yes.
- **create issue**: check `git remote get-url origin` is the real repo and not a template or fork. Run `gh issue list -R <o/r> --search "<keywords>"` for duplicates. Create with `gh issue create -R <o/r> --title … --body …`. If `python3 "$R/lib/brainkit_config.py" board.enabled` is `true` and the repo is not in `board.exempt_repos`, add it yourself: `ITEM=$(gh project item-add <board.project> --owner <board.owner> --url <url> --format json --jq .id)`, then, when `board.project_id`, `board.status_field` and `board.default_option` are set, `gh project item-edit --project-id <project_id> --id "$ITEM" --field-id <status_field> --single-select-option-id <default_option>` (read each value with `brainkit_config.py board.<key>`). If the add fails, say so. With the board off, skip this.
- **leave in now.md**: run `brain_now.py upsert` on the owning thread, or name the thread in its Next.
- **drop**: write nothing and delete nothing. Note "dropped" in the log.

## 6. Tracker
Only if `python3 "$R/lib/brainkit_config.py" tracker.kind` is not `none`: update your tracker here. Find the item for each thread and reuse a match even if it is worded differently; capture a new one only for a meaningful deliverable with a stable key (e.g. `github:owner/repo#123`). Add the resume one-liner as a comment, and change the status only for a real change: done only when the work is finished and verified. No secrets or transcripts in item text. If the tracker is unreachable, write "tracker: not synced" and continue. With `kind = "none"`, mark this step skipped.

## 7. Backup
If `"$R/scripts/brain_backup.sh"` exists, run it. It handles pathspecs, the size guard, the secret scan, commit, pull-rebase, push and the HEAD check. It never force-pushes.
Otherwise mark the backup **manual** and print the commands below for the user. Do not run them yourself in this mode. Never force-push.
```bash
cd "$B" && git add -- . && gitleaks protect --staged \
 && git commit -m "brain: backup $(date +%FT%R)" && git pull --rebase && git push
```

## 8. Verification table
| step | result | ids |
|---|---|---|
| running work | ok · N recorded | job ids |
| distil | ok/failed per thread | thread ids, handoff paths |
| verify_anchors | ok / N unverified | — |
| now.md | ok | upserted/closed ids |
| condense | ok · N archived | paths |
| rebuild | ok | brain_rebuild line |
| leftovers | ok · choices | issue URLs, commits |
| tracker | ok / not synced / skipped (none) | item ids |
| backup | ok / manual / failed | commit SHA |
Each cell is ok, failed or skipped, with a reason. Never write ok for a step that did not run.

## 9. Final line
`Clean state. Resume with $safai-resume in <repo>.` If something failed, write `Not clean: <step>, <why>.` instead.
