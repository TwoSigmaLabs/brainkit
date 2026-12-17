---
name: secrets-index
description: Where each secret lives (names only, never values); read this before asking for a credential
tags: [project:memory, kind:reference, topic:security]
status: live
---
# Secrets index

Names only. Values live in your OS secret store via `brainkit secret set NAME`.
Use a value inside the one command that needs it: `eval "$(brainkit secret env NAME)" && <command>`.

| name | purpose | store | notes |
|---|---|---|---|
