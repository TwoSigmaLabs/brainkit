#!/usr/bin/env bash
# brain_backup.sh [--dry-run] [--no-push]
# Commit and push the brain folder ([brain].path) to its git remote ([git].backup_remote).
#   - stages only explicit pathspecs inside the brain (never `git add -A`)
#   - refuses any staged file over 5 MB
#   - secret scan: `gitleaks protect --staged` when installed, else a built-in regex scan
#   - commit "brain: backup <ts>", pull --rebase (3 tries), plain push (never force),
#     then verifies local HEAD == remote branch head
# Exit: 0 ok or nothing to do · 2 usage/not a repo · 3 secret or size guard hit ·
#       4 non-fast-forward / rebase conflict (resolve by hand) · 5 push or verify failed
# --dry-run prints what would be staged and scanned, and changes nothing.
set -euo pipefail
S="$(cd "$(dirname "$(python3 -c 'import os,sys;print(os.path.realpath(sys.argv[1]))' "${BASH_SOURCE[0]}")")" && pwd)"
CONF="$S/../lib/brainkit_config.py"
DRY=0; PUSH=1
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --no-push) PUSH=0 ;;
    -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "brain_backup: unknown arg $a" >&2; exit 2 ;;
  esac
done
BRAIN="$(python3 -c 'import sys;sys.path.insert(0,sys.argv[1]);from brainkit_config import brain_path;print(brain_path())' "$S/../lib")"
REMOTE="$(python3 "$CONF" git.backup_remote)"; REMOTE="${REMOTE:-origin}"
MAX=$((5 * 1024 * 1024))
say() { echo "brain_backup: $*"; }
[ -d "$BRAIN" ] || { say "no brain folder at $BRAIN"; exit 2; }
git -C "$BRAIN" rev-parse --is-inside-work-tree >/dev/null 2>&1 || { say "$BRAIN is not a git repo (brainkit init it)"; exit 2; }
TOP="$(git -C "$BRAIN" rev-parse --show-toplevel)"
cd "$TOP"
REL="$(python3 -c 'import os,sys;print(os.path.relpath(sys.argv[1],sys.argv[2]))' "$BRAIN" "$TOP")"

# Explicit pathspecs: the brain's tracked content types, inside the brain only.
SPECS=()
for g in '*.md' '*.json' '*.jsonl' '*.txt' '*.yml' '*.yaml' '*.toml' '*.csv' '*.png' '*.jpg' '*.svg' '*.html' '.gitignore' '*.gitkeep'; do
  SPECS+=(":(glob)$( [ "$REL" = . ] && echo "" || echo "$REL/")**/$g")
done

# Files to back up: changed, new (not ignored) and deleted paths matching the pathspecs.
FILES=()
while IFS= read -r -d '' f; do FILES+=("$f"); done < <(git ls-files -z -m -o -d --exclude-standard -- "${SPECS[@]}" | sort -zu)
too_big() { [ -f "$1" ] && [ "$(wc -c < "$1" | tr -d ' ')" -gt "$MAX" ]; }

if [ "$DRY" = 1 ]; then
  say "dry run in $TOP (brain: $REL, remote: $REMOTE)"
  [ "${#FILES[@]}" -eq 0 ] && say "nothing to stage"
  for f in ${FILES[@]+"${FILES[@]}"}; do
    if too_big "$f"; then echo "  would REFUSE (over 5 MB): $f"; else echo "  would stage: $f"; fi
  done
  if git remote get-url "$REMOTE" >/dev/null 2>&1; then say "would push to $REMOTE"; else say "no remote '$REMOTE': would commit locally only"; fi
  exit 0
fi

for f in ${FILES[@]+"${FILES[@]}"}; do
  if too_big "$f"; then say "refusing $f (over 5 MB); add it to the brain .gitignore"; exit 3; fi
done
[ "${#FILES[@]}" -gt 0 ] && git add -A -- "${FILES[@]}"
STAGED="$(git diff --cached --name-only -- "$REL")"
if [ -z "$STAGED" ]; then
  say "nothing new to commit"
else
  # secret guard: gitleaks when installed, plus a built-in regex scan either way
  if command -v gitleaks >/dev/null 2>&1; then
    if ! gitleaks protect --staged --no-banner --redact >/dev/null 2>&1; then
      git reset -q -- "$REL"; say "gitleaks found a possible secret in staged brain files (run: gitleaks protect --staged --redact -v)"; exit 3
    fi
  fi
  hits="$(git diff --cached -U0 -- "$REL" | grep -E '^\+' | grep -nE \
    '(AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|xox[baprs]-[A-Za-z0-9-]{10,}|sk-[A-Za-z0-9_-]{32,}|AIza[0-9A-Za-z_-]{35}|(password|passwd|secret|api_?key|token)["'"'"' ]*[:=] *["'"'"'][^"'"'"' ]{8,})' \
    | head -3 | sed -E 's/^([0-9]+:.{0,14}).*/\1.../' || true)"
  if [ -n "$hits" ]; then git reset -q -- "$REL"; say "possible secret in staged brain files (regex scan). First hits, truncated:"; echo "$hits"; exit 3; fi
  # commit only the brain paths, even when the brain sits inside a bigger repo
  git -c core.hooksPath=/dev/null commit -q -m "brain: backup $(date +%Y-%m-%dT%H:%M:%S%z)" -- "$REL" >/dev/null
  say "committed $(echo "$STAGED" | wc -l | tr -d ' ') file(s)"
fi

[ "$PUSH" = 1 ] || { say "--no-push: done"; exit 0; }
if ! git remote get-url "$REMOTE" >/dev/null 2>&1; then say "no remote '$REMOTE': local commit only"; exit 0; fi
BR="$(git branch --show-current)"
[ -n "$BR" ] || { say "detached HEAD; not pushing"; exit 5; }

ok=0
for i in 1 2 3; do
  if git ls-remote --exit-code --heads "$REMOTE" "$BR" >/dev/null 2>&1; then
    if ! git pull -q --rebase "$REMOTE" "$BR" >/dev/null 2>&1; then
      git rebase --abort >/dev/null 2>&1 || true
      say "pull --rebase failed (conflict or diverged history); resolve by hand in $TOP"; exit 4
    fi
  fi
  if out="$(git push -q "$REMOTE" "HEAD:refs/heads/$BR" 2>&1)"; then ok=1; break; fi
  if echo "$out" | grep -qiE 'non-fast-forward|fetch first|rejected'; then
    [ "$i" = 3 ] && { say "push rejected as non-fast-forward after 3 tries"; exit 4; }
    sleep $((i * 2)); continue
  fi
  say "push failed: $(echo "$out" | tail -1)"; exit 5
done
[ "$ok" = 1 ] || exit 5
LOCAL="$(git rev-parse HEAD)"
REMOTE_HEAD="$(git ls-remote "$REMOTE" "refs/heads/$BR" | cut -f1)"
[ "$LOCAL" = "$REMOTE_HEAD" ] || { say "verify failed: local $LOCAL != $REMOTE/$BR $REMOTE_HEAD"; exit 5; }
say "pushed $BR to $REMOTE (${LOCAL:0:12})"
