#!/usr/bin/env bash
# Wait for a GitHub Actions run or a PR's checks without dying on a transient API error.
# `gh run watch` / `gh pr checks --watch` abort on the FIRST failed request (no retry), so a
# short network blip kills the watcher. This polls instead.
#   scripts/gh-wait.sh run <owner/repo> <run-id> [interval-s]
#   scripts/gh-wait.sh pr  <owner/repo> <pr-number> [interval-s]
# Exit 0 = success/all green, 1 = failure, 2 = gave up (max 120 polls).
set -u
kind=$1; repo=$2; id=$3; every=${4:-30}
for _ in $(seq 1 120); do
  case $kind in
    run) s=$(gh run view "$id" -R "$repo" --json status,conclusion --jq '"\(.status) \(.conclusion)"' 2>/dev/null) ;;
    pr)  s=$(gh pr view "$id" -R "$repo" --json statusCheckRollup --jq '
           ([.statusCheckRollup[]|select((.status // "COMPLETED")!="COMPLETED")]|length) as $p
           | ([.statusCheckRollup[]|select((.conclusion // .state) as $c | $c=="FAILURE" or $c=="ERROR" or $c=="TIMED_OUT")]|length) as $f
           | if $p>0 then "in_progress " else (if $f>0 then "completed failure" else "completed success" end) end' 2>/dev/null) ;;
  esac
  case "$s" in
    "completed success") echo "$s"; exit 0 ;;
    completed*) echo "$s"; exit 1 ;;
  esac
  sleep "$every"   # empty $s = API blip: just poll again
done
echo "gave up"; exit 2
