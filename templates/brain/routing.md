---
name: routing
description: Which model and effort each kind of task runs on, and how the ledger changes the table.
tags: ["kind:rule", "topic:memory"]
status: live
updated: 2026-12-17
---
# Model routing

Pick the cheapest model and effort that does the task as well as Opus would (≥98%
of the result). Usage limits last longer that way, so more can run. The table below
is the starting rule set; the ledger changes it (see "How it evolves").

## Prices ($/MTok, input / output; cache read)
Opus 5.5 4 / 20; 0.20 · Sonnet 5.5 2 / 10; 0.20 · Haiku 5.5 0.10 / 0.50; 0.01 · Fable 5.1 10 / 50; 0.25.
Sonnet costs half of Opus; Haiku about 1/40. Check current prices before relying on them; the same numbers live in `scripts/routing-report` (PRICE).

## Where routing happens in Claude Code
1. **Session model**: `/model`, or `"model"` in settings. The main loop plans, routes and judges.
2. **Per agent**: the `model` and `effort` params on the Agent tool, or `model:`/`effort:` in `.claude/agents/*.md`.
   Always set them. A subagent with no `model` inherits the session model, so a whole fan-out
   can end up on the most expensive model.
3. **Per Workflow stage**: `agent(prompt, {model, effort})`.

## The table (kind → model / effort)
Kinds are the ledger's vocabulary (`brainkit routing-report` KINDS).

| kind | model | effort | why |
|---|---|---|---|
| web-fetch, search-summarise (Explore, grep fan-outs, read-and-report) | haiku | low | reading and quoting; no judgment |
| mechanical-edit (renames, formatting, exact-brief fix rounds) | sonnet | low | brief says exactly what to change |
| test-fix, docs-writing | sonnet | medium | |
| code-build (feature work from a clear spec/plan) | sonnet | high | raise effort before raising the model |
| research (web or codebase, synthesis into a report) | sonnet | medium | |
| code-review (first review of an ordinary diff) | sonnet | high | |
| code-review of migrations, grants, RLS/privacy, auth, payments | opus | medium | a miss is expensive |
| debug (hard, cross-system or after one failed attempt) | opus | medium | |
| architecture, design choices, promotion decisions | opus | high | |
| security-privacy, migration | opus | high | |
| judge-verify (Workflow verify/judge stages, final review before merge) | opus | medium | |
| plan-route | session model | — | the main loop itself |

Rules that go with it:
- **Sonnet is the default** for any subagent not matched above. Opus only for the opus rows.
- **Effort before model**: try Sonnet at a higher effort before switching to Opus.
- **Escalate on evidence, not fear**: when a Sonnet run fails its check (tests, review, a wrong
  answer), rerun that task on Opus and give it an `up` verdict in the ledger. Don't start on Opus "to be safe".
- Fable sessions plan and route only; execution goes to subagents per this table.
- Adversarial reviews: a second vendor's model (for example `codex exec`), medium effort.

## How it evolves
1. At `/close-session` (step 2b) the session runs `brainkit routing-report <sid>`: every loop with its
   model, effort, tokens, $ and a Sonnet what-if, flagging subagents that inherited their model.
2. The session judges each subagent (not trivial ones under $0.05): **right**, **down** (a cheaper
   model/effort would have done it as well) or **up** (it fell short or was redone), with a kind
   from the table, and appends the rows with `brainkit routing-report --add` to `routing/ledger.jsonl`.
3. `brainkit routing-report --summary` aggregates the ledger. A row of the table changes only when
   ≥3 verdicts across ≥2 sessions point the same way and none point the other way. Make the change
   here and add a Changelog line with the evidence. One-off hunches go nowhere.

## Changelog
