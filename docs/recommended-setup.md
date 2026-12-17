# Recommended setup alongside brainkit

Not installed by brainkit; add what you want.

| Plugin | Use |
|---|---|
| superpowers@claude-plugins-official | brainstorming, debugging, TDD, plans |
| ponytail@ponytail | smallest solution that works |
| codex@openai-codex | second-vendor adversarial review |
| context7, feature-dev, pr-review-toolkit, security-guidance, frontend-design (claude-plugins-official) | docs lookup, review, UI |
| pyright-lsp, typescript-lsp (claude-plugins-official) | code intelligence |

- **Status line.** The context warning needs a status line that writes `$TMPDIR/claude-ctx-<session>.json` (`{"used_pct": 72, "timestamp": <epoch>}`). Without one it stays silent.
- **Layout.** Keep one hub folder with your repos under it and set `[brain].hub`. It drives the repo map, the open-items scan and `prune-worktrees`.
