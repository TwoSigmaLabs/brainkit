# Security policy

## Reporting a vulnerability

Please report security problems privately, not in a public issue. Use GitHub private vulnerability reporting on this repository (Security tab, "Report a vulnerability"). If that is unavailable, open a public issue that says only "security contact requested" and contains no details, and a maintainer will arrange a private channel.

Include the affected version or commit, what an attacker can do, and steps to reproduce.

## Never include secrets

Do not put tokens, passwords, API keys, private keys, brain contents, session transcripts or personal paths in an issue, pull request or report. Redact them. If you accidentally published a secret, rotate it first, then tell us.

## Scope

In scope: the hooks, the CLI, the scripts, the install and uninstall flow, and anything that could write a secret to disk, run unintended commands or edit agent config without consent.

Known limits, not vulnerabilities: the guard hooks are pattern checks and can be bypassed by commands built from variables, `eval` or script files. They are a safety net, not a sandbox.

## Response

This is a small project. Expect an acknowledgement within a week. Fixes for confirmed issues ship in a patch release with a note in the release notes.
