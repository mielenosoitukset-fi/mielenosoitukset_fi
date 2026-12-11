#!/bin/bash
# Full competitor benchmark as lock-wrapped chunks of at most about ten minutes,
# so lab runs on the shared workstation never overlap (VELOCITY rule: one
# browser at a time, /usr/bin/lockf on /tmp/moso-velocity-bench.lock).
#
#   scripts/perf/competitors/run-chunks.sh <output base path without extension>
#
# Each chunk takes the lock, then checks the one-minute load average. If the
# load is at or above MAX_LOAD (default: the CPU count), the chunk releases the
# lock without measuring and the driver tries again 15 s later, for as long as
# it takes. There is no fallback that measures anyway. The lock is held only
# while measuring. Every sample records the load regardless.
set -u
self="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
here="$(dirname "$self")"
lock="${MOSO_BENCH_LOCK:-/tmp/moso-velocity-bench.lock}"
runs="${RUNS:-15}"
max_load="${MAX_LOAD:-$(sysctl -n hw.ncpu)}"
busy=80

one_minute_load() { sysctl -n vm.loadavg | awk '{print $2}'; }

# Runs under the lock: measure only when the machine is quiet enough.
if [ "${1:-}" = "__chunk" ]; then
  shift
  base="$1"
  shift
  load="$(one_minute_load)"
  awk -v l="$load" -v m="$max_load" 'BEGIN { exit !(l < m) }' || exit "$busy"
  export MOSO_BENCH_LOCK="$lock" MOSO_BENCH_MAX_LOAD="$max_load"
  exec node "$here/journeys.mjs" --out "$base" "$@"
fi

base="${1:?output base path}"

chunk() {
  local tries=0 rc
  while :; do
    /usr/bin/lockf -k "$lock" "$self" __chunk "$base" "$@"
    rc=$?
    [ "$rc" -eq "$busy" ] || break
    tries=$((tries + 1))
    if [ $((tries % 40)) -eq 1 ]; then
      echo "$(date '+%H:%M:%S %Z') waiting: load $(one_minute_load) >= ${max_load} before chunk: $*" >&2
    fi
    sleep 15
  done
  [ "$rc" -eq 0 ] || echo "$(date '+%H:%M:%S %Z') chunk failed (exit ${rc}): $*" >&2
}

for ((run = 0; run < runs; run++)); do
  chunk --run-offset "$run" --runs 1 --profiles mobile --steps home,list,detail
  chunk --run-offset "$run" --runs 1 --profiles mobile --steps location,search
  chunk --run-offset "$run" --runs 1 --profiles desktop
done
node "$here/journeys.mjs" --summarize "$base"
