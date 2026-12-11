#!/bin/bash
# Full competitor benchmark as lock-wrapped chunks of at most about ten minutes,
# so lab runs on the shared workstation never overlap (VELOCITY rule: one
# browser at a time, /usr/bin/lockf on /tmp/moso-velocity-bench.lock).
#
#   MOSO_PROD_GATE=... MOSO_PROD_WINDOWS=... MOSO_OWNER_SESSION=... \
#     scripts/perf/competitors/run-chunks.sh <output base path without extension>
#
# The three variables name the private production-testing gate file and
# test-window ledger and the session that owns the run; journeys.mjs makes no
# production request without them (prod-guard.mjs).
#
# Each chunk takes the lock, then checks the one-minute load average. If the
# load is at or above MAX_LOAD (default: the CPU count), the chunk releases the
# lock without measuring. journeys.mjs does the same when the production gate is
# closed or it is night in Helsinki (22:00-10:00). Either way the driver tries
# the same chunk again later (15 s, or 5 minutes at night), for as long as it
# takes. If production shows trouble (challenge, 403, 429, 5xx, failed load,
# slow TTFB, changed address, overrun), journeys.mjs exits 82 and the driver
# stops for good.
#
# The lock is not fair, so after every chunk the driver waits GAP seconds
# (default 10) outside the lock, giving other lanes a turn. RUNS (default 16:
# the first run is the warm-up the mission harness leaves out of the statistics)
# and START_RUN (default 0, for resuming) choose the runs.
set -u
self="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
here="$(dirname "$self")"
lock="${MOSO_BENCH_LOCK:-/tmp/moso-velocity-bench.lock}"
runs="${RUNS:-16}"
start_run="${START_RUN:-0}"
gap="${GAP:-10}"
max_load="${MAX_LOAD:-$(sysctl -n hw.ncpu)}"
busy=80
stopped=82

one_minute_load() { sysctl -n vm.loadavg | awk '{print $2}'; }

# Runs under the lock: measure only when the machine is quiet enough.
if [ "${1:-}" = "__chunk" ]; then
  shift
  base="$1"
  shift
  load="$(one_minute_load)"
  if ! awk -v l="$load" -v m="$max_load" 'BEGIN { exit !(l < m) }'; then
    [ -n "${MOSO_CHUNK_STATUS:-}" ] && echo "load ${load} >= ${max_load}" > "$MOSO_CHUNK_STATUS"
    exit "$busy"
  fi
  export MOSO_BENCH_LOCK="$lock" MOSO_BENCH_MAX_LOAD="$max_load"
  exec node "$here/journeys.mjs" --out "$base" "$@"
fi

base="${1:?output base path}"
for name in MOSO_PROD_GATE MOSO_PROD_WINDOWS MOSO_OWNER_SESSION; do
  if [ -z "${!name:-}" ]; then
    echo "${name} is not set; production steps would never run. See the header of this script." >&2
    exit 2
  fi
done
status_file="$(mktemp -t moso-chunk-status)"
export MOSO_CHUNK_STATUS="$status_file"

chunk() {
  local tries=0 rc
  while :; do
    /usr/bin/lockf -k "$lock" "$self" __chunk "$base" "$@"
    rc=$?
    [ "$rc" -eq "$busy" ] || break
    tries=$((tries + 1))
    reason="$(cat "$status_file" 2>/dev/null)"
    if [ $((tries % 40)) -eq 1 ]; then
      echo "$(date '+%H:%M:%S %Z') waiting (${reason}) before chunk: $*" >&2
    fi
    case "$reason" in
      night*) sleep 300 ;;
      *) sleep 15 ;;
    esac
  done
  if [ "$rc" -eq "$stopped" ]; then
    echo "$(date '+%H:%M:%S %Z') STOPPED: production auto-pause during chunk: $*" >&2
    exit "$stopped"
  fi
  [ "$rc" -eq 0 ] || echo "$(date '+%H:%M:%S %Z') chunk failed (exit ${rc}): $*" >&2
  sleep "$gap"
}

for ((run = start_run; run < runs; run++)); do
  chunk --run-offset "$run" --runs 1 --profiles mobile --steps home,list
  chunk --run-offset "$run" --runs 1 --profiles mobile --steps detail,location
  chunk --run-offset "$run" --runs 1 --profiles mobile --steps search
  chunk --run-offset "$run" --runs 1 --profiles desktop --steps home,list,detail
  chunk --run-offset "$run" --runs 1 --profiles desktop --steps location,search
done
node "$here/journeys.mjs" --summarize "$base"
