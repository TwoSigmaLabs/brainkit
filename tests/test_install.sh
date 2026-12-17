#!/usr/bin/env bash
# Install smoke test in a throwaway HOME: install, re-install (idempotent), doctor, memq,
# brain_now, checkpoint_pointer, uninstall (brain survives, user settings survive).
# Never touches your real ~/.claude: HOME is a temp dir for the whole run.
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME"
unset BRAIN_DIR HUB_DIR BRAINKIT_CONFIG CLAUDE_HOME CODEX_HOME BRAINKIT_RECORD 2>/dev/null || true
export PATH="$HOME/.local/bin:$PATH"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid
export CLAUDE_CODE_SESSION_ID="11112222-aaaa-bbbb-cccc-000000000001"
PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); echo "ok   $*"; }
bad()  { FAIL=$((FAIL+1)); echo "FAIL $*"; }
check() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else bad "$d"; fi; }

# Copy the kit so hooks/skills written concurrently by others cannot race this test.
KIT="$T/kit"; mkdir -p "$KIT"
(cd "$SRC" && tar --exclude .git --exclude __pycache__ -cf - .) | (cd "$KIT" && tar -xf -)
if [ ! -f "$KIT/templates/settings-fragment.json" ]; then
  echo "note: no templates/settings-fragment.json in the kit yet; using a test fragment"
  mkdir -p "$KIT/hooks"; printf '#!/bin/sh\nexit 0\n' > "$KIT/hooks/test-hook.sh"
  cat > "$KIT/templates/settings-fragment.json" <<'JSON'
{"merge": {"env": {"BRAINKIT_TEST": "1"}},
 "replace": {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "bash \"__BRAINKIT_ROOT__/hooks/test-hook.sh\" start", "timeout": 5}]}],
                       "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "bash \"{{BRAINKIT_DIR}}/hooks/test-hook.sh\" bash"}]}]}}}
JSON
fi
for s in safai safai-resume close-session memory-lookup; do
  [ -f "$KIT/skills/$s/SKILL.md" ] || { mkdir -p "$KIT/skills/$s"; printf -- '---\nname: %s\ndescription: stub\n---\n' "$s" > "$KIT/skills/$s/SKILL.md"; }
done
[ -d "$KIT/skills-codex" ] || { mkdir -p "$KIT/skills-codex/safai"; printf -- '---\nname: safai\ndescription: stub\n---\n' > "$KIT/skills-codex/safai/SKILL.md"; }

# Pre-existing user state that must survive.
mkdir -p "$HOME/.claude/skills/safai" "$HOME/.codex"
echo "my own safai" > "$HOME/.claude/skills/safai/SKILL.md"
printf '# My rules\n- be brief\n' > "$HOME/.claude/CLAUDE.md"
cat > "$HOME/.claude/settings.json" <<'JSON'
{"statusLine": {"type": "command", "command": "my-status"},
 "env": {"KEEP": "yes"},
 "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo user-hook"}]}]}}
JSON

echo "== install"
bash "$KIT/install.sh" --brain "$HOME/brain" --yes > "$T/install1.log" 2>&1 || { cat "$T/install1.log"; bad "install exits 0"; }
grep -E '^  (created|wrote|linked|merged|updated|backup)' "$T/install1.log" | sed 's/^/   | /' | head -20
B="$HOME/brain"
check "config written" test -f "$HOME/.config/brainkit/brainkit.toml"
check "brain has now.md" test -f "$B/now.md"
check "brain has index/vocab.json" test -f "$B/index/vocab.json"
check "brain is a git repo with a commit" git -C "$B" rev-parse HEAD
check "brainkit on PATH" test "$(command -v brainkit)" = "$HOME/.local/bin/brainkit"
check "scripts link" test -L "$HOME/.brainkit/scripts"
check "lib link (skills call ~/.brainkit/lib)" test -L "$HOME/.brainkit/lib"
check "config CLI: brain_path" test "$(python3 "$HOME/.brainkit/lib/brainkit_config.py" brain_path)" = "$(cd "$HOME/brain" && pwd -P)"
check "config CLI: get list as JSON" test "$(python3 "$HOME/.brainkit/lib/brainkit_config.py" get git.protected_branches)" = '["main", "master", "develop", "release/*"]'
check "skill safai linked" test -L "$HOME/.claude/skills/safai"
for s in gh-quick-issue gh-plan-tasks; do check "skill $s linked" test -L "$HOME/.claude/skills/$s"; done
for a in worker-sonnet task-runner; do check "agent $a linked" test -L "$HOME/.claude/agents/$a.md"; done
for f in routing.md feedback.md needs-user.md; do check "brain has $f" test -f "$HOME/brain/$f"; done
check "foreign skill backed up" bash -c "ls '$HOME'/.brainkit/backups/*/safai/SKILL.md"
check "codex skill linked" bash -c "ls -d '$HOME'/.codex/skills/* | head -1 | xargs test -L"
check "AGENTS.md block" grep -q 'brainkit:begin' "$HOME/.codex/AGENTS.md"
check "CLAUDE.md keeps user text" grep -q 'be brief' "$HOME/.claude/CLAUDE.md"
check "CLAUDE.md has block with brain path" grep -q "$(cd "$B" && pwd -P)/README.md" "$HOME/.claude/CLAUDE.md"
check "settings keeps user hook + statusLine" python3 -c "
import json,sys; d=json.load(open('$HOME/.claude/settings.json'))
cmds=[h['command'] for g in d['hooks']['SessionStart'] for h in g['hooks']]
assert 'echo user-hook' in cmds and any('$KIT' in c for c in cmds), cmds
assert d['statusLine']['command']=='my-status' and d['env']['KEEP']=='yes'"
check "hook placeholders substituted" bash -c "! grep -qE '__BRAINKIT_ROOT__|\{\{BRAINKIT_DIR\}\}' '$HOME/.claude/settings.json'"

echo "== re-install is a no-op"
S1="$(shasum "$HOME/.claude/settings.json" "$HOME/.claude/CLAUDE.md" "$HOME/.codex/AGENTS.md")"
bash "$KIT/install.sh" --brain "$HOME/brain" --yes > "$T/install2.log" 2>&1 || bad "second install exits 0"
S2="$(shasum "$HOME/.claude/settings.json" "$HOME/.claude/CLAUDE.md" "$HOME/.codex/AGENTS.md")"
check "settings/CLAUDE.md/AGENTS.md unchanged" test "$S1" = "$S2"
check "one brainkit block in CLAUDE.md" test "$(grep -c 'brainkit:begin' "$HOME/.claude/CLAUDE.md")" = 1
check "second run reports nothing new" bash -c "! grep -qE '^  (created|wrote|linked|merged|updated)' '$T/install2.log'"

echo "== doctor"
if brainkit doctor > "$T/doctor.log" 2>&1; then ok "doctor exits 0"; else bad "doctor exits 0"; cat "$T/doctor.log"; fi
grep -E '^  (missing|warn)' "$T/doctor.log" | sed 's/^/   | /' || true

echo "== memq"
cat > "$B/facts/deploy.md" <<'MD'
---
name: deploy-runbook
description: How to deploy the api service - build the image, run migrations, then switch traffic
tags: [project:hub, kind:fact, topic:deploy]
status: live
---
# Deploy runbook
Run migrations before switching traffic.
MD
check "memq index" brainkit memq index
check "memq finds the fact" bash -c "brainkit memq 'how do we switch traffic' | head -1 | grep -q deploy.md"
check "memq synonym hit (rollout -> deploy)" bash -c "brainkit memq rollout | grep -q deploy.md"
check "memq doctor runs" brainkit memq doctor

echo "== brain_now"
check "now upsert" brainkit now upsert --id hub--smoke --title "Smoke test" --state "running" --next "finish"
check "now list shows it" bash -c "brainkit now list | grep -q hub--smoke"
check "now upsert same id updates in place" brainkit now upsert --id hub--smoke --title "Smoke test" --state "done" --next "none"
check "one line for the id" test "$(grep -c 't:hub--smoke' "$B/now.md")" = 1

echo "== checkpoint_pointer"
W="$T/work/api"; mkdir -p "$W"; git -C "$W" init -q; git -C "$W" commit -q --allow-empty -m init
TID="$(cd "$W" && brainkit checkpoint thread-id --topic "login fix")"
check "thread id is <repo>--<topic>" test "$TID" = "api--login-fix"
mkdir -p "$B/threads/$TID"
(cd "$W" && brainkit checkpoint scaffold --topic "login fix" 2>/dev/null) > "$B/threads/$TID/handoff.md"
echo "# Resume in one line" >> "$B/threads/$TID/handoff.md"
check "pointer write" bash -c "cd '$W' && brainkit checkpoint write --thread '$TID' --summary s --resume 'carry on'"
check "pointer show finds it" bash -c "cd '$W' && brainkit checkpoint show --json | grep -q '\"thread\": \"$TID\"'"
check "session pointer file" test -f "$B/checkpoints/LATEST/sid-11112222.json"

echo "== uninstall"
brainkit uninstall --yes > "$T/uninstall.log" 2>&1 || bad "uninstall --yes exits 0"
check "brain survives" test -f "$B/facts/deploy.md"
check "skill link removed" test ! -e "$HOME/.claude/skills/safai"
check "brainkit removed from PATH dir" test ! -e "$HOME/.local/bin/brainkit"
check "CLAUDE.md block removed, user text kept" bash -c "grep -q 'be brief' '$HOME/.claude/CLAUDE.md' && ! grep -q brainkit: '$HOME/.claude/CLAUDE.md'"
check "AGENTS.md block removed" bash -c "! grep -q brainkit: '$HOME/.codex/AGENTS.md'"
check "settings: our hooks gone, user state kept" python3 -c "
import json; d=json.load(open('$HOME/.claude/settings.json'))
assert '$KIT' not in json.dumps(d), d
assert [h['command'] for g in d['hooks']['SessionStart'] for h in g['hooks']]==['echo user-hook']
assert d['statusLine']['command']=='my-status' and d['env']=={'KEEP':'yes'}, d"

echo "== no TTY and no --yes: agent config is refused (exit 3)"
H2="$T/home2"; mkdir -p "$H2/.claude"; echo '{"env": {"A": "1"}}' > "$H2/.claude/settings.json"; echo "# mine" > "$H2/.claude/CLAUDE.md"
set +e; HOME="$H2" bash "$KIT/install.sh" --brain "$H2/brain" < /dev/null > "$T/noyes.log" 2>&1; rc=$?; set -e
check "exit code 3" test "$rc" = 3
check "settings.json untouched" test "$(cat "$H2/.claude/settings.json")" = '{"env": {"A": "1"}}'
check "CLAUDE.md untouched" test "$(cat "$H2/.claude/CLAUDE.md")" = "# mine"
check "says to re-run with --yes" grep -q -- '--yes' "$T/noyes.log"
check "prints the preview" grep -q 'settings.json change preview' "$T/noyes.log"

echo "== settings.json whose hooks is not an object"
H3="$T/home3"; mkdir -p "$H3/.claude"; echo '{"hooks": "oops", "model": "x"}' > "$H3/.claude/settings.json"
set +e; HOME="$H3" bash "$KIT/install.sh" --brain "$H3/brain" --yes > "$T/badhooks.log" 2>&1; rc=$?; set -e
check "install still exits 0" test "$rc" = 0
check "warns about the bad value" grep -q 'expected an object, found str' "$T/badhooks.log"
check "hooks is now an object with ours, other keys kept" python3 -c "
import json; d=json.load(open('$H3/.claude/settings.json'))
assert isinstance(d['hooks'], dict) and '$KIT' in json.dumps(d['hooks']) and d['model']=='x', d"
check "old value kept in the backup" bash -c "grep -q oops '$H3'/.brainkit/backups/*/settings.json"
check "doctor survives it" env HOME="$H3" python3 "$KIT/brainkit.py" doctor

echo "-- test_install: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
