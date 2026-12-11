#!/bin/bash
# Full competitor benchmark as lock-wrapped chunks of at most about ten minutes,
# so lab runs on the shared workstation never overlap (VELOCITY rule: one
# browser at a time, /usr/bin/lockf on /tmp/moso-velocity-bench.lock).
#
#   scripts/perf/competitors/run-chunks.sh <output base path without extension>
#
# Before each chunk it waits (up to ten minutes) for the one-minute load average
# to fall below MAX_LOAD; every sample records the load anyway.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
base="${1:?output base path}"
lock="${MOSO_BENCH_LOCK:-/tmp/moso-velocity-bench.lock}"
runs="${RUNS:-15}"
max_load="${MAX_LOAD:-$(( $(sysctl -n hw.ncpu) / 2 ))}"

wait_for_load() {
  local i load
  for i in $(seq 1 40); do
    load="$(sysctl -n vm.loadavg | awk '{print $2}')"
    if awk -v l="$load" -v m="$max_load" 'BEGIN { exit !(l < m) }'; then return 0; fi
    sleep 15
  done
  echo "load still ${load} after waiting; running anyway (recorded per sample)" >&2
}

chunk() {
  wait_for_load
  MOSO_BENCH_LOCK="$lock" /usr/bin/lockf -k "$lock" node "$here/journeys.mjs" --out "$base" "$@" \
    || echo "chunk failed: $*" >&2
}

for ((run = 0; run < runs; run++)); do
  chunk --run-offset "$run" --runs 1 --profiles mobile --steps home,list,detail
  chunk --run-offset "$run" --runs 1 --profiles mobile --steps location,search
  chunk --run-offset "$run" --runs 1 --profiles desktop
done
node "$here/journeys.mjs" --summarize "$base"
