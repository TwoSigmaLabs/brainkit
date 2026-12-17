#!/usr/bin/env bash
# Script tests on fixture data in a throwaway HOME: memq ranking/filters, verify_anchors good and
# bad, brain_backup (dry run, real push to a temp bare remote, non-fast-forward), secret (file
# backend), brain_now cap, build_index with and without a hub.
set -euo pipefail
K="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
S="$K/scripts"
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
export HOME="$T/home"; mkdir -p "$HOME/.claude/projects"
export BRAINKIT_CONFIG="$T/brainkit.toml"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.invalid
unset BRAIN_DIR HUB_DIR 2>/dev/null || true
B="$T/brain"
cat > "$BRAINKIT_CONFIG" <<EOF
[brain]
path = "$B"
max_threads = 2
[index]
include_claude_memory = false
EOF
PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); echo "ok   $*"; }
bad()  { FAIL=$((FAIL+1)); echo "FAIL $*"; }
check() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else bad "$d"; fi; }
code() { set +e; "$@" >/dev/null 2>&1; local c=$?; set -e; echo "$c"; }

# ---------------------------------------------------------------- fixture brain
cp -R "$K/templates/brain" "$B"
note() { mkdir -p "$(dirname "$B/$1")"; cat > "$B/$1"; }
note facts/database.md <<'MD'
---
name: database-access
description: Postgres primary runs on port 5433 behind the bastion; read replicas are lagging up to 30s
tags: [project:hub, kind:fact, topic:db]
status: live
---
# Database access
MD
note facts/ci.md <<'MD'
---
name: ci-runners
description: Self-hosted CI runners deregister under load; rerun the job when the queue is quiet
tags: [project:hub, kind:trap, topic:ci]
status: live
---
MD
note archive/2026-01/old-db.md <<'MD'
---
name: database-access-old
description: Postgres primary used to run on port 5432 before the move
tags: [project:hub, kind:fact, topic:db]
status: superseded
---
MD
note personal/secret-diary.md <<'MD'
postgres diary
MD
note projects/nofm.md <<'MD'
# A note without frontmatter
It links to [[missing-note]] and mentions postgres once.
MD
mkdir -p "$HOME/.claude/projects/-x/memory"
echo "postgres auto memory" > "$HOME/.claude/projects/-x/memory/auto.md"

echo "== memq"
check "index builds" python3 "$S/memq" index
check "top hit is the live db fact" bash -c "python3 '$S/memq' 'postgres port' | head -1 | grep -q facts/database.md"
check "synonym: db -> postgres" bash -c "python3 '$S/memq' 'db' | grep -q facts/database.md"
check "archive ranked below live" bash -c "python3 '$S/memq' 'postgres primary port' | grep -n . | grep old-db | grep -qv '^1:'"
check "--kind filter" bash -c "python3 '$S/memq' runners --kind trap | grep -q facts/ci.md && ! python3 '$S/memq' runners --kind fact | grep -q facts/ci.md"
check "--status live hides archive" bash -c "! python3 '$S/memq' postgres --status live | grep -q old-db"
check "personal/ not indexed" bash -c "! grep -q secret-diary '$B/index/memory-index.jsonl'"
check "claude memory off by config" bash -c "! grep -q 'claude/' '$B/index/memory-index.jsonl'"
check "--json output parses" bash -c "python3 '$S/memq' postgres --json | python3 -c 'import json,sys; assert json.load(sys.stdin)'"
check "doctor reports missing frontmatter + broken link" bash -c "python3 '$S/memq' doctor | grep -q 'missing-note'"
check "no match exits 1" test "$(code python3 "$S/memq" zzzqqq)" = 1

echo "== new helpers"
if python3 "$(dirname "$0")/test_checkpoint_stale.py" >/dev/null; then ok "checkpoint stale"; else bad "checkpoint stale"; fi
K="$(cd "$(dirname "$0")/.." && pwd)"
if python3 "$K/brainkit.py" prune-worktrees | grep -q "nothing to do\|SAFE\|KEEP" || [ -n "${HUB_DIR:-}" ]; then ok "prune-worktrees dry run"; else bad "prune-worktrees dry run"; fi
if python3 "$K/brainkit.py" test-slots | grep -Eq '^[0-9]+$'; then ok "test-slots"; else bad "test-slots"; fi
if BRAINKIT_GATE_SLOT_DIR="$(mktemp -d)" python3 "$K/brainkit.py" gate-slot echo hi 2>/dev/null | grep -qx hi; then ok "gate-slot"; else bad "gate-slot"; fi
if echo '{"sid8":"t","agent":"a","kind":"debug","model":"sonnet","effort":"low","verdict":"right"}' | python3 "$K/brainkit.py" routing-report --add >/dev/null && python3 "$K/brainkit.py" routing-report --summary | grep -q debug; then ok "routing ledger"; else bad "routing ledger"; fi

L="$(mktemp -d)"; ln -s "$L" "$L.link"
if BRAINKIT_GATE_SLOT_DIR="$L.link" python3 "$K/brainkit.py" gate-slot true 2>/dev/null; then bad "gate-slot refuses a symlinked dir"; else ok "gate-slot refuses a symlinked dir"; fi
rm -f "$L.link"


echo "== brain_now cap (max_threads = 2)"
python3 "$S/brain_now.py" upsert --id a--one --title A --state s --next n >/dev/null
python3 "$S/brain_now.py" upsert --id a--two --title B --state s --next n >/dev/null
check "third thread refused with exit 2" test "$(code python3 "$S/brain_now.py" upsert --id a--three --title C --state s --next n)" = 2
check "close moves line to archive" bash -c "python3 '$S/brain_now.py' close --id a--one && grep -q a--one '$B/archive/now-closed.md' && ! grep -q 't:a--one' '$B/now.md'"

echo "== build_index"
check "no hub: no INDEX.md" bash -c "python3 '$S/build_index.py' | grep -q 'no hub configured' && test ! -f '$B/INDEX.md'"
mkdir -p "$T/hub/repo1"; git -C "$T/hub/repo1" init -q
check "hub set: INDEX.md lists the repo" bash -c "HUB_DIR='$T/hub' python3 '$S/build_index.py' >/dev/null && grep -q repo1 '$B/INDEX.md'"
rm -f "$B/INDEX.md"

echo "== verify_anchors"
R="$T/repo"; mkdir -p "$R"; git -C "$R" init -q; echo x > "$R/f"; git -C "$R" add f; git -C "$R" commit -q -m one
SHA="$(git -C "$R" rev-parse --short=10 HEAD)"
cat > "$T/good.md" <<EOF
---
name: t
git_root: $R
---
- commit $SHA in the repo
- file $R/f exists
- link https://example.com/docs
- unverified: $T/nope-but-marked
EOF
cat > "$T/bad.md" <<EOF
---
name: t
git_root: $R
---
- missing path $T/does-not-exist.txt
- commit deadbeef12 does not exist
EOF
check "good handoff exits 0" bash -c "cd '$R' && bash '$S/verify_anchors.sh' '$T/good.md' --offline"
check "bad handoff exits 1" test "$(cd "$R" && code bash "$S/verify_anchors.sh" "$T/bad.md" --offline)" = 1
check "bad handoff names the missing path" bash -c "cd '$R' && bash '$S/verify_anchors.sh' '$T/bad.md' --offline | grep -q 'MISSING path.*does-not-exist'"

echo "== brain_backup"
git -C "$B" init -q; git -C "$B" add -A; git -C "$B" commit -q -m init
git init -q --bare "$T/remote.git"; git -C "$B" remote add origin "$T/remote.git"
BR="$(git -C "$B" branch --show-current)"
echo "new fact" > "$B/facts/new.md"
check "dry run exits 0 and lists the file" bash -c "bash '$S/brain_backup.sh' --dry-run | grep -q 'facts/new.md'"
check "dry run changes nothing" bash -c "git -C '$B' status --porcelain | grep -q 'facts/new.md' && test -z \"\$(git -C '$T/remote.git' branch)\""
check "backup commits and pushes" bash "$S/brain_backup.sh"
check "remote head == local head" test "$(git -C "$T/remote.git" rev-parse "$BR")" = "$(git -C "$B" rev-parse HEAD)"
check "nothing to do is exit 0" bash "$S/brain_backup.sh"
echo "token = 'abcdefghijklmnop1234'" > "$B/facts/leak.md"
check "secret-looking content is refused (exit 3)" test "$(code bash "$S/brain_backup.sh")" = 3
rm "$B/facts/leak.md"
head -c 6000000 /dev/zero > "$B/facts/big.json"
check "file over 5 MB is refused (exit 3)" test "$(code bash "$S/brain_backup.sh")" = 3
rm "$B/facts/big.json"
# diverge the remote: another clone pushes a conflicting edit to the same file
git clone -q "$T/remote.git" "$T/other"; echo "theirs" > "$T/other/now.md"; git -C "$T/other" commit -qam theirs; git -C "$T/other" push -q
echo "mine" > "$B/now.md"
check "conflicting history is exit 4" test "$(code bash "$S/brain_backup.sh")" = 4

echo "== secret (file backend)"
export BRAINKIT_SECRET_BACKEND=file
check "set from stdin" bash -c "printf 'selftest\n' | bash '$S/secret' set TEST_NAME"
check "get returns the value" test "$(bash "$S/secret" get TEST_NAME)" = selftest
check "file is 0600" bash -c "ls -l '$HOME/.config/brainkit/secrets/brainkit/TEST_NAME' | grep -q '^-rw-------'"
check "env prints an export line" bash -c "bash '$S/secret' env TEST_NAME | grep -q \"^export TEST_NAME='selftest'\""
check "missing name exits 3" test "$(code bash "$S/secret" get NOPE)" = 3
check "rm deletes" bash -c "bash '$S/secret' rm TEST_NAME && test \"\$(set +e; bash '$S/secret' get TEST_NAME >/dev/null 2>&1; echo \$?)\" = 3"
check "bad name rejected" test "$(code bash "$S/secret" set ../x)" = 2

echo "== session_key"
check "env session id wins" bash -c "CLAUDE_CODE_SESSION_ID=abcd1234-0000 bash '$S/session_key.sh' --json | grep -q '\"sid8\": \"abcd1234\"'"

echo "== config loader on older Pythons"
CFGT=$(cd "$(mktemp -d)" && pwd -P); printf '[brain]\npath = "%s/kb"\n[context]\nwarn_pct = 61\n[git]\nprotected_branches = ["main", "trunk"]\n' "$CFGT" > "$CFGT/b.toml"
for PY in python3 /usr/bin/python3; do
  [ -x "$(command -v $PY)" ] || continue
  V=$($PY -c 'import sys;print("%d.%d"%sys.version_info[:2])')
  check "py$V brain_path from toml" bash -c "[ \"\$(env -u BRAIN_DIR -u HUB_DIR BRAINKIT_CONFIG='$CFGT/b.toml' $PY '$K/lib/brainkit_config.py' brain_path)\" = '$CFGT/kb' ]"
  check "py$V int + list values" bash -c "BRAINKIT_CONFIG='$CFGT/b.toml' $PY '$K/lib/brainkit_config.py' get context.warn_pct | grep -qx 61 && BRAINKIT_CONFIG='$CFGT/b.toml' $PY '$K/lib/brainkit_config.py' get git.protected_branches | grep -q trunk"
done

echo "-- test_scripts: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
