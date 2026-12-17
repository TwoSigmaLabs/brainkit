#!/bin/bash
# gate-slot.sh <command...>: run a gate in one of N per-user slots (default 3, or 2 while the 1-minute load is 20 or more) at nice 10, so the
# machine never oversubscribes. Blocks until a slot is free.
# Waiters are served first come, first served (ticket queue), so no run starves behind later ones.
# ponytail: mkdir locks (macOS has no flock); a slot or ticket whose owner PID is dead is reclaimed.
NMAX=${BRAINKIT_GATE_SLOTS:-3}; D=${BRAINKIT_GATE_SLOT_DIR:-/tmp/brainkit-gate-slots-$(id -u)}; Q="$D/queue"; mkdir -p -m 700 "$D"
# /tmp is shared: use the folder only if it is really ours
[ -d "$D" ] && [ ! -L "$D" ] && [ -O "$D" ] && chmod 700 "$D" || { echo "[gate-slot] refusing $D: not a directory owned by you" >&2; exit 1; }
mkdir -p "$Q"
T="$Q/$(perl -MTime::HiRes=time -e 'printf "%017.6f", time').$$"; : > "$T"
# a signal must end the waiter too: a trap that only removes the ticket leaves it polling forever with no ticket
trap 'rm -f "$T"' EXIT; trap 'rm -f "$T"; exit 143' INT TERM
while true; do
  # third slot only while the 1-minute load is under 20
  l=$(uptime | sed "s/.*load average[s]*: *//" | awk -F"[ ,]" "{print int(\$1)}"); N=$NMAX; [ "$NMAX" -gt 2 ] && [ "$l" -ge 20 ] && N=2
  for t in "$Q"/*; do [ -e "$t" ] && ! kill -0 "${t##*.}" 2>/dev/null && rm -f "$t"; done
  free=0
  for i in $(seq 1 "$N"); do
    L="$D/slot$i.lock"
    if [ -d "$L" ] && ! kill -0 "$(cat "$L/pid" 2>/dev/null)" 2>/dev/null; then rm -rf "$L"; fi
    [ -d "$L" ] || free=$((free+1))
  done
  # only the oldest $free tickets may take a slot
  if [ "$free" -gt 0 ] && ls "$Q" | sort | head -n "$free" | grep -qx "${T##*/}"; then
    for i in $(seq 1 "$N"); do
      L="$D/slot$i.lock"
      if mkdir "$L" 2>/dev/null; then
        echo $$ > "$L/pid"; rm -f "$T"; trap 'rm -rf "$L"' EXIT; trap 'rm -rf "$L"; exit 143' INT TERM
        echo "[gate-slot] slot $i acquired $(date '+%H:%M:%S') pid $$ for: $*" >&2
        nice -n 10 "$@"; rc=$?
        echo "[gate-slot] slot $i released $(date '+%H:%M:%S') rc=$rc" >&2
        exit $rc
      fi
    done
  fi
  sleep 5
done
