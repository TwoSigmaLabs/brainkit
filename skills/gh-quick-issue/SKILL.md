---
name: gh-quick-issue
description: Quickly log a single GitHub issue and add it to a project. Use when you spot a bug, find something to fix, or want to capture a quick task during a session. Triggers on "log this issue", "add issue to repo", "push this to GitHub", "create an issue for this", "track this bug", "file an issue", "add to backlog", "quick issue", or any request to quickly capture a problem or task as a GitHub issue. Unlike gh-plan-tasks (batch task planning), this is for fast single-issue creation.
---

# Quick GitHub Issue

Log a single issue to a GitHub repo and add it to a project. No fuss.

## Flow

### 1. Ask for Repo

Always ask which repo. If a git remote is detected, suggest it as default:

```bash
gh repo view --json nameWithOwner -q '.nameWithOwner' 2>/dev/null
```

Ask: "Which repo? (detected: `owner/repo`)" — user confirms or overrides.

### 2. Create the Issue

Short title, 1-3 sentence body. Nothing more.

```bash
gh issue create \
  --repo OWNER/REPO \
  --title "<concise title>" \
  --body "<1-3 sentences>"
```

Add `--label`, `--assignee`, or `--milestone` only if user mentions them.

### 3. Add to Project

Ask which project:

```bash
gh project list --owner OWNER --format json
```

Then add:

```bash
gh project item-add PROJECT_NUMBER --owner OWNER --url ISSUE_URL
```

If user already named a project, skip listing.

### 4. Report

```
Created #142: "Fix null check in auth middleware"
Added to project: "Sprint 12"
```

Done.

## Auth

If project commands fail: `gh auth refresh -s project`

## Project board
Only when `board.enabled` is true (`python3 "$HOME/.brainkit/lib/brainkit_config.py" board.enabled`): every issue created here goes on the board in the same step, unless the repo is in `board.exempt_repos`. The post-issue hook replies with the exact `gh project item-add` / `item-edit` commands (ids from brainkit.toml). Without the hook, read `board.owner`, `board.project`, `board.project_id`, `board.status_field` and `board.default_option` with the same command and run them yourself. If the add fails, say so. With the board off, ask which project, or skip.

Before any `gh issue` or `gh pr` write, check `git remote get-url origin` is your repo, not a template or fork.
