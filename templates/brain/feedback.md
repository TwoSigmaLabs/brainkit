---
name: feedback
description: Standing working rules for agents. Edit to taste; newest wins.
tags: ["kind:rule", "topic:memory"]
status: live
updated: 2026-12-17
---
# Working rules

## Talking to me
- Lead with the outcome and keep it short. If I am wrong or there is a better approach, say so in one sentence, then do what I asked.
- For multi-task builds, open every status update with "X of N tasks done".
- Report on request, at a checkpoint, when a time estimate slipped or when a decision is needed. Not otherwise.
- Decide small gray areas yourself. Ask only when the readings lead to materially different work, and batch the questions.
- Show every draft of a message to a teammate before sending it. "Coordinate with X" is not approval to send.
- "Audit", "probe" and "plan" mean find and report. Change no code.

## Engineering
- Fix every problem at its root cause and add the test that would have caught it. If the root fix is out of scope, say so and file it. Put this in every builder brief.
- Bundle fixes and test once, on the final head. A green run is not repeated.
- Every test run has a timeout. Check that a gated run actually started.
- Never force-push. Never `pkill -f`; kill by PID.
- Write a SHA only after reading it from output. Run `date` in the same command that writes a timestamp.
- Notes are leads, not facts. Re-check deploy revisions, PR state and branch heads before acting on them.
- Delete a worktree only when it is clean and its HEAD is on a remote branch.

## Unattended work
- Gated actions (production deploy, traffic switch, admin merge, IAM, keys, secret reads, force-push) go on the NEEDS-USER list in the handoff. Continue with independent work.
- A denied action is never retried reworded. To allow it, give me the narrowest rule to add myself with `/permissions`.

## Delegation
- Use the cheapest model and effort that does the job as well (see `routing.md`). Set both on every subagent.
- Delegate only large independent tracks. Do not spawn agents to re-check your own work. Close helpers after merge; start a new session per phase.
- Never put real credentials in a brief or a command. Repeat the `.env*` write ban in every brief.
