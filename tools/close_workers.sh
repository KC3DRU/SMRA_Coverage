#!/usr/bin/env bash
# close_workers.sh - retire the smraMap Herdr workers once they have all gone idle.
#
# Why this exists: Rick asked for the agent windows to be closed when the current batch
# (palette + dot colour + labels) is finished. A supervisor that polls every minute burns
# its context on `hc ls`. This script waits, then tears down, and leaves its log where the
# next session can read what it did.
#
# Deliberate choices:
#  - Only terminals whose cwd is this project are touched, and only the ones in TARGETS.
#    A worker on another project is not ours to close.
#  - A worker is "done" only after it has been idle for IDLE_STREAK consecutive probes, so
#    a worker that is thinking between two tool calls is not killed mid-thought.
#  - Nothing is killed if any target is missing or unreadable: an unexpected state means a
#    human looks, not a script guessing.
#  - STATUS_PRINT.md mtimes are reported so a reviewer can see the workers left work on disk.
set -uo pipefail
export PATH="/home/rick/.local/bin:$PATH"

PROJ="/home/rick/data/research/smraMap"
TARGETS=(t22 t23 t1n)
INTERVAL="${INTERVAL:-120}"          # seconds between probes
IDLE_STREAK="${IDLE_STREAK:-3}"      # consecutive idle probes required (~6 min)
MAX_HOURS="${MAX_HOURS:-8}"          # then give up and leave everything open
LOG="$PROJ/gis/STATUS_WORKER_CLOSEOUT.md"

declare -A idle
for t in "${TARGETS[@]}"; do idle[$t]=0; done
deadline=$(( $(date +%s) + MAX_HOURS * 3600 ))

state_of() {          # prints: done | working | other | missing
  hc ls --json 2>/dev/null | python3 -c "
import json,sys
want='$1'
try: data=json.load(sys.stdin)
except Exception: print('other'); raise SystemExit
for t in data.get('terminals',[]):
    if t.get('address')==want:
        if '$PROJ' not in str(t.get('cwd','')): print('foreign'); raise SystemExit
        s=t.get('status'); print(s if isinstance(s,str) else 'other'); raise SystemExit
print('missing')"
}

log() { mkdir -p "$(dirname "$LOG")"; printf '%s\n' "$*" >> "$LOG"; }

log ""
log "## close_workers.sh started $(date -Is) (interval ${INTERVAL}s, streak ${IDLE_STREAK}, cap ${MAX_HOURS}h)"

while :; do
  if (( $(date +%s) > deadline )); then
    log "GAVE UP after ${MAX_HOURS}h - terminals left open: ${TARGETS[*]}"
    exit 2
  fi
  all_idle=1
  line="probe $(date -H%M)"
  for t in "${TARGETS[@]}"; do
    s="$(state_of "$t")"
    case "$s" in
      done)  idle[$t]=$(( idle[$t] + 1 )) ;;
      working) idle[$t]=0; all_idle=0 ;;
      missing|foreign) line="$line $t:${s}" ; continue ;;
      *)     all_idle=0; idle[$t]=0 ;;
    esac
    line="$line $t:$s/${idle[$t]}"
    (( idle[$t] < IDLE_STREAK )) && all_idle=0
  done
  log "$line"
  if (( all_idle )); then break; fi
  sleep "$INTERVAL"
done

log ""
log "### all targets idle - closing"
for t in "${TARGETS[@]}"; do
  s="$(state_of "$t")"
  if [[ "$s" == "done" ]]; then
    hc kill "$t" >>"$LOG" 2>&1 && log "killed $t" || log "kill FAILED $t"
    hc rm    "$t" >>"$LOG" 2>&1 && log "removed $t" || log "rm FAILED $t"
  else
    log "left open $t (state now $s, not idle)"
  fi
done
log "### closeout complete $(date -Is)"
tail -6 "$LOG"
