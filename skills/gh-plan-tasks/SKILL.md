---
name: gh-plan-tasks
description: Create GitHub Issues from task breakdowns and add them to GitHub Projects. Use when planning features, refactors, reviews, or any work that needs to be turned into trackable GitHub issues. Triggers on phrases like "create issues", "add tasks to GitHub", "plan tasks", "break into issues", "push to GitHub project", "create GitHub tasks", or after any planning session where tasks need to become GitHub issues. Also use when user says "add to project", "assign tasks", or "create tickets".
---

# GitHub Task Planner

Convert task breakdowns from planning sessions into GitHub Issues and add them to GitHub Projects.

## Workflow

### 1. Gather Tasks

Collect tasks from one of these sources:
- Current conversation context (planning session, feature discussion, refactor plan)
- An existing task list or plan document the user points to
- User provides tasks directly

### 2. Detect Repository

Auto-detect repo from git remote:

```bash
gh repo view --json nameWithOwner -q '.nameWithOwner'
```

If not in a git repo or user wants a different repo, ask for `OWNER/REPO`.

### 3. Detect Project (if requested)

List available projects:

```bash
gh project list --owner OWNER --format json
```

Ask user to pick one, or skip if they don't want project integration.

### 4. Confirm Task Breakdown

Present tasks to user in this format before creating:

```
Tasks to create (3 issues):

1/3: Refactor auth middleware
     → Extract token validation into separate module

2/3: Add rate limiting to API endpoints
     → Implement per-route rate limits with Redis

3/3: Update API documentation
     → Reflect new auth flow and rate limit headers
```

Wait for user confirmation before proceeding.

### 5. Create Issues

For each task, create a GitHub issue using `gh issue create`:

```bash
gh issue create \
  --repo OWNER/REPO \
  --title "Task 1/N: <title>" \
  --body "$(cat <<'EOF'
<description>

## Acceptance Criteria
- [ ] <criterion 1>
- [ ] <criterion 2>

## References
- <link to relevant docs, files, or context>
EOF
)" \
  --label "<labels>" \
  --assignee "<assignee>" \
  --project "<project-title>"
```

**Issue body guidelines:**
- Keep description to 2-3 sentences max
- 2-4 acceptance criteria as checkboxes
- Link references only if they exist (docs, files, related issues)
- Skip sections that have no content — don't add empty headers

**The `--project` flag** on `gh issue create` adds the issue to a project directly. No need for separate `gh project item-add` unless adding existing issues.

### 6. Report Results

After creating all issues, summarize:

```
Created 3 issues in owner/repo:
  #101 - Task 1/3: Refactor auth middleware
  #102 - Task 2/3: Add rate limiting to API endpoints
  #103 - Task 3/3: Update API documentation

Added to project: "Sprint 12"
```

## Handling Labels and Assignees

- Ask user for labels if not obvious from context. Common: `enhancement`, `refactor`, `bug`, `documentation`
- Ask for assignee only if user wants to assign. Support `@me` for self-assignment
- If user specifies a milestone, use `--milestone`

## Adding Existing Issues to a Project

If issues already exist and just need to be added to a project:

```bash
gh project item-add PROJECT_NUMBER --owner OWNER --url https://github.com/OWNER/REPO/issues/ISSUE_NUMBER
```

## Updating Project Fields

To set custom project fields (status, priority, sprint, etc.) after adding:

```bash
# Get the item ID
ITEM_ID=$(gh project item-list PROJECT_NUMBER --owner OWNER --format json -q '.items[] | select(.content.number == ISSUE_NUMBER) | .id')

# Get the field ID
FIELD_ID=$(gh project field-list PROJECT_NUMBER --owner OWNER --format json -q '.fields[] | select(.name == "Status") | .id')

# Update the field (for single-select fields, use the option ID)
gh project item-edit --project-id PROJECT_ID --id $ITEM_ID --field-id $FIELD_ID --single-select-option-id OPTION_ID
```

Only update project fields if the user specifically asks for it.

## Auth Requirements

If `gh project` commands fail with permission errors, instruct user to run:

```bash
gh auth refresh -s project
```

## Project board
Only when `board.enabled` is true (`python3 "$HOME/.brainkit/lib/brainkit_config.py" board.enabled`): every issue created here goes on the board in the same step, unless the repo is in `board.exempt_repos`. The post-issue hook replies with the exact `gh project item-add` / `item-edit` commands (ids from brainkit.toml). Without the hook, read `board.owner`, `board.project`, `board.project_id`, `board.status_field` and `board.default_option` with the same command and run them yourself. If the add fails, say so. With the board off, ask which project, or skip.

Before any `gh issue` or `gh pr` write, check `git remote get-url origin` is your repo, not a template or fork.
