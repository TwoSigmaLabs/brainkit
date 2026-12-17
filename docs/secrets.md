# Secrets

Names and locations live in `<brain>/SECRETS-INDEX.md`. Values live only in your OS secret store. The tool is `brainkit secret` (the script is `scripts/secret`).

## The rule

1. You hand over a secret once, by running `brainkit secret set NAME` yourself. It uses a hidden prompt, so nothing lands in argv or shell history.
2. Add a row for NAME to `SECRETS-INDEX.md` (name, purpose, store, notes). Never a value.
3. Agents check the index before asking you for any credential.
4. Agents use it inside the one command that needs it: `eval "$(brainkit secret env NAME)" && <command>`.
5. Never echo, log, paste or commit a value. Never write a `.env*` file. Never capture `secret get` output into a file or report.

## Commands

| command | does |
|---|---|
| `brainkit secret get NAME` | print the value; exit 3 if missing |
| `brainkit secret set NAME` | store it (tty prompt, or one line on stdin) |
| `brainkit secret env NAME...` | print `export` lines for `eval` (invalid identifier characters become `_`) |
| `brainkit secret rm NAME` | delete it |
| `brainkit secret list` | index names, store column, and whether each resolves |
| `brainkit secret check` | exit 1 listing index rows that do not resolve |
| `brainkit secret backend` | show which backend is in use |

## Backends

Chosen automatically, or forced with `BRAINKIT_SECRET_BACKEND`:

| backend | when | where |
|---|---|---|
| `keychain` | macOS | login Keychain, service = `[secrets].keychain_service` (default `brainkit`), account = NAME |
| `secret-tool` | Linux with libsecret | attributes `service=<service> account=NAME` |
| `file` | fallback | `~/.config/brainkit/secrets/<service>/NAME`, directory `0700`, files `0600`, plain text |

The first time an app reads a Keychain item, macOS asks for access. Click **Always Allow** once per app (Terminal, your IDE, Codex) so unattended runs do not block. `list` and `check` never prompt.

## Extension point: cloud secret managers

brainkit does not ship a cloud fallback. If you keep production secrets in a cloud secret manager, wrap the shim in your own script. Try `brainkit secret get NAME` first, then call your provider's CLI, and keep the same exit code 3 for "missing".
