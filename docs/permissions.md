# Permissions (optional guide)

brainkit does not change your Claude Code permissions. It adds hooks and a documentation snippet only. This page is a starting point if you want fewer prompts during long or unattended runs.

## The model

Claude Code reads `permissions.allow`, `permissions.ask` and `permissions.deny` from `~/.claude/settings.json`. An `ask` rule overrides a matching `allow`, so a gated action still prompts even if a broad allow elsewhere matches. In auto mode, anything neither allowed nor asked goes to the permission classifier.

## Suggested allow rules (read-only and local)

```json
{"permissions": {"allow": [
  "Bash(brainkit memq *)",
  "Bash(brainkit now list*)",
  "Bash(brainkit checkpoint show*)",
  "Bash(brainkit checkpoint candidates*)",
  "Bash(brainkit verify-anchors *)",
  "Bash(brainkit running-work*)",
  "Bash(brainkit open-items*)",
  "Bash(gh pr view *)",
  "Bash(gh pr checks *)",
  "Bash(gh run list *)",
  "Bash(gh run view *)"
]}}
```

## Suggested always-ask rules

```json
{"permissions": {"ask": [
  "Bash(git push --force*)",
  "Bash(git push -f *)",
  "Bash(git push * main*)",
  "Bash(git push * master*)",
  "Bash(gh pr merge * --admin*)",
  "Bash(brainkit secret get *)"
]}}
```

## Tips

- Rules match the command as typed. Chained commands (`;`, `&&`, `|`) need every part to match, so agents should run single-purpose commands.
- Edit `settings.json` yourself, or with `/update-config` in an interactive session. Agents editing their own settings are usually blocked by the classifier, and that is intended.
- When an action is denied, the agent should say what was blocked and give you the command to run with `!`. It should never retry the action reworded.
