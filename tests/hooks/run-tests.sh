#!/usr/bin/env bash
# Runs every hook against tests/hooks/fixtures/*.json in a throwaway sandbox: temp HOME, temp brain, temp hub,
# temp brainkit.toml, and stubs for gh/security/secret-tool/curl/osascript/afplay/notify-send.
# The hooks run with a PATH where `jq` fails, which proves they need only bash + python3. The runner and the
# fixture `check` snippets themselves use jq (a dev-only dependency).
# Fixture file: {"script": "<hook>.sh", "args": [...], "cases": [{name, input, expect, match?, env?, setup?, check?, args?}]}
#   expect: deny | ask | context | none | text | any     match: ERE on stdout     check: bash snippet (T, OUT set), must exit 0
#   Placeholders: @T@ sandbox root, @MAIN@ repo on main, @FEAT@ repo on feat/x, @WT@ linked worktree of MAIN,
#   @HUB@ hub root, @TMPL@ repo whose origin is a template owned by someone else.
# Options: BRAINKIT_TEST_PYTHON=/path/to/python3 runs the hooks with that interpreter (e.g. a 3.9 without tomllib).
set -euo pipefail
command -v jq >/dev/null || { echo "run-tests.sh needs jq (dev only; the hooks themselves do not)"; exit 2; }
TD="$(cd "$(dirname "$0")" && pwd)"
HN="$(cd "$TD/../../hooks" && pwd)"
T=$(mktemp -d "${TMPDIR:-/tmp}/bkhooktest.XXXXXX")
trap 'rm -rf "$T"' EXIT
T=$(cd "$T" && pwd)   # TMPDIR often ends in "/"; normalise so paths compare
mkdir -p "$T/home/.brainkit/state" "$T/home/.brainkit/logs" "$T/home/.claude" "$T/brain" "$T/hub" "$T/stub" "$T/nojq" "$T/bridge"
g() { git -c user.email=t@t -c user.name=t -c init.defaultBranch=main -c commit.gpgsign=false "$@" >/dev/null 2>&1; }
MAIN="$T/hub/repo"; FEAT="$T/hub/feat"; WT="$T/hub/repo-x-wt"; TMPL="$T/hub/tmpl"
for r in "$MAIN" "$FEAT" "$TMPL"; do mkdir -p "$r"; g -C "$r" init; echo a > "$r/a.txt"; g -C "$r" add .; g -C "$r" commit -m init; done
g -C "$MAIN" remote add origin https://github.com/acme-org/repo.git
g -C "$FEAT" remote add origin https://github.com/acme-org/feat.git
g -C "$TMPL" remote add origin https://github.com/someone/Template-x.git
g -C "$FEAT" checkout -b feat/x
g -C "$MAIN" worktree add "$WT" -b wt-branch
echo 'print(1)' > "$MAIN/x.py"; g -C "$MAIN" add x.py

cat > "$T/brainkit.toml" <<EOF
# full test config: every optional module on
[brain]
path = "$T/brain"
hub = "$T/hub"
[git]
protected_branches = ["main", "master", "develop", "release/*"]
allowed_owners = ["acme-org", "acme-labs", "octo-self"]
require_issue_ref = true
simplify_hint = true
[tracker]
kind = "mcp"
mcp_name = "tracker"
[board]
enabled = true
owner = "acme-org"
project = "3"
project_id = "PROJ_NODE"
status_field = "FIELD_X"
default_option = "OPT_BACKLOG"
exempt_repos = ["acme-org/handbook"]
[secrets]
keychain_service = "brainkit-test"
[notify]
desktop = true
ntfy_keychain_account = "ntfy-topic"
ntfy_server = "https://ntfy.example"
quiet_hours = ["23:00", "08:00"]
[context]
warn_pct = 70
critical_pct = 80
[index]
include_claude_memory = true
[hooks]
audit_log = true
backup_transcript = true
EOF
cat > "$T/min.toml" <<EOF
# minimal config: what a new user gets (defaults), plus a custom milestone command
[brain]
path = "$T/brain"
[index]
include_claude_memory = false
[hooks]
milestone_commands = ["make release"]
EOF

cat > "$T/stub/gh" <<'EOF'
#!/bin/sh
case "$*" in *isTemplate*) case "$3" in *emplate*) echo true ;; *) echo false ;; esac ;; esac
EOF
printf '#!/bin/sh\n[ -f "$STUB_TOPIC_FILE" ] && cat "$STUB_TOPIC_FILE" || exit 44\n' > "$T/stub/security"
cp "$T/stub/security" "$T/stub/secret-tool"
for b in curl osascript afplay notify-send; do printf '#!/bin/sh\necho "%s $*" >> "$STUB_CALLS"\n' "$b" > "$T/stub/$b"; done
printf '#!/bin/sh\necho "jq is not available to hooks" >&2\nexit 127\n' > "$T/nojq/jq"
if [ -n "${BRAINKIT_TEST_PYTHON:-}" ]; then ln -s "$BRAINKIT_TEST_PYTHON" "$T/nojq/python3"; fi
chmod +x "$T/stub/"* "$T/nojq/"*
export HOME="$T/home" BRAINKIT_CONFIG="$T/brainkit.toml" BRAINKIT_OWN_LOADER="${BRAINKIT_OWN_LOADER:-}" \
  NOTIFY_DRY=1 CTX_BRIDGE_DIR="$T/bridge" STUB_CALLS="$T/calls" STUB_TOPIC_FILE="$T/topic" PATH="$T/stub:$PATH"
unset BRAINKIT_HOME CLAUDE_HOME HUB_DIR BRAIN_DIR CLAUDE_PROJECTS_DIR GITLEAKS_BIN NOTIFY_HOUR PHONE_C BRAINKIT_PLATFORM || true
export T MAIN FEAT WT TMPL
HOOKPATH="$T/nojq:$PATH"

pass=0; fail=0
for fx in "$TD"/fixtures/*.json; do
  J=$(sed -e "s|@MAIN@|$MAIN|g; s|@FEAT@|$FEAT|g; s|@WT@|$WT|g; s|@TMPL@|$TMPL|g; s|@HUB@|$T/hub|g; s|@T@|$T|g" "$fx")
  script=$(jq -r .script <<<"$J")
  echo "--- $(basename "$fx") ($script)"
  n=$(jq '.cases|length' <<<"$J")
  for ((i = 0; i < n; i++)); do
    C=$(jq -c ".cases[$i]" <<<"$J")
    name=$(jq -r .name <<<"$C"); exp=$(jq -r '.expect // "any"' <<<"$C"); match=$(jq -r '.match // ""' <<<"$C")
    setup=$(jq -r '.setup // ""' <<<"$C"); check=$(jq -r '.check // ""' <<<"$C")
    envs=(); while IFS= read -r kv; do [ -n "$kv" ] && envs+=("$kv"); done < <(jq -r '.env // {} | to_entries[] | "\(.key)=\(.value)"' <<<"$C")
    args=(); while IFS= read -r a; do [ -n "$a" ] && args+=("$a"); done < <(jq -r '(.args // ($J.args) // [])[]' --argjson J "$J" <<<"$C")
    [ -n "$setup" ] && { (cd "$T" && eval "$setup") || true; }
    OUT=$(jq -c '.input' <<<"$C" | (cd "$T" && env PATH="$HOOKPATH" ${envs[@]+"${envs[@]}"} bash "$HN/$script" ${args[@]+"${args[@]}"}) 2>"$T/err") || true
    if [ -z "$OUT" ]; then got=none
    elif ! jq -e . >/dev/null 2>&1 <<<"$OUT"; then got=text
    else got=$(jq -r '.hookSpecificOutput.permissionDecision // (if .hookSpecificOutput.additionalContext then "context" else "other" end)' <<<"$OUT" 2>/dev/null || echo text)
    fi
    ok=1
    [ "$exp" != any ] && [ "$got" != "$exp" ] && ok=0
    [ -n "$match" ] && ! grep -qE -- "$match" <<<"$OUT" && ok=0
    [ -n "$check" ] && ! (cd "$T" && OUT="$OUT" eval "$check") >/dev/null 2>&1 && ok=0
    grep -qE 'Traceback|hooklib [a-z-]+ error|jq is not available' "$T/err" && ok=0   # a swallowed exception is a failure
    if [ $ok = 1 ]; then pass=$((pass + 1)); echo "PASS  $name"
    else fail=$((fail + 1)); echo "FAIL  $name  (expected $exp${match:+ /$match/}, got $got) out=${OUT:0:300} err=$(head -c 300 "$T/err")"; fi
  done
done
echo "=== $pass passed, $fail failed"
[ "$fail" = 0 ]
