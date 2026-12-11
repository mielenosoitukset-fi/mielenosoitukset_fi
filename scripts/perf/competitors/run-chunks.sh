#!/bin/bash
# Full competitor benchmark as chunks of about ten minutes, each run through the
# mission's first-come-first-served lab queue (`velocity-lab-run`, which takes
# /tmp/moso-velocity-bench.lock), so lab runs on the shared workstation never
# overlap (VELOCITY rule: one browser at a time, no direct lockf on the lab
# lock). On a machine without the queue, LAB_QUEUE=lockf runs each chunk under
# a plain `lockf -k` on the lock instead. CHUNK_MAX_MINUTES (default 16) is the
# queue's hard limit for one chunk: chunks take about 6 to 9 minutes, and the
# production guard ends a chunk itself at 15 minutes.
#
#   MOSO_PROD_GATE=... MOSO_PROD_WINDOWS=... MOSO_OWNER_SESSION=... \
#     scripts/perf/competitors/run-chunks.sh <output base path without extension>
#
# The three variables name the private production-testing gate file and
# test-window ledger and the session that owns the run; journeys.mjs makes no
# production request without them (prod-guard.mjs).
#
# Each chunk takes the lock and runs. journeys.mjs releases the lock without
# measuring when the production gate is closed or it is night in Helsinki
# (22:00-10:00); the driver then tries the same chunk again later (15 s, or
# 5 minutes at night), for as long as it takes. If production shows trouble
# (challenge, 403, 429, 5xx, failed load, slow TTFB, changed address,
# overrun), journeys.mjs exits 82 and the driver stops for good.
#
# A chunk whose samples ran on a busy machine (1-minute load p50 above the CPU
# count) is provisional: journeys.mjs keeps its samples apart and the driver
# takes the chunk again after the main pass, in up to RETAKE_ROUNDS rounds
# (default 3). Provisional chunks of the warm-up run are not taken again; its
# samples are left out of the statistics anyway. MAX_LOAD, when set, also keeps
# a chunk from starting at or above that 1-minute load.
#
# The driver skips chunks already in the results, so after a stop it can be
# started again with the same arguments. The lock is not fair, so after every
# chunk the driver waits GAP seconds (default 10) outside the lock. RUNS
# (default 16: the first run is the warm-up the mission harness leaves out of
# the statistics) and START_RUN (default 0) choose the runs.
set -u
self="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
here="$(dirname "$self")"
lock="${MOSO_BENCH_LOCK:-/tmp/moso-velocity-bench.lock}"
runs="${RUNS:-16}"
start_run="${START_RUN:-0}"
gap="${GAP:-10}"
warmup_runs="${WARMUP_RUNS:-1}"
retake_rounds="${RETAKE_ROUNDS:-3}"
max_load="${MAX_LOAD:-}"
lab_queue="${LAB_QUEUE:-velocity-lab-run}"
chunk_max_minutes="${CHUNK_MAX_MINUTES:-16}"
busy=80
provisional=81
stopped=82

# Runs under the lab lock (taken by the queue or by lockf).
if [ "${1:-}" = "__chunk" ]; then
  shift
  base="$1"
  shift
  if [ -n "$max_load" ]; then
    load="$(sysctl -n vm.loadavg | awk '{print $2}')"
    if ! awk -v l="$load" -v m="$max_load" 'BEGIN { exit !(l < m) }'; then
      [ -n "${MOSO_CHUNK_STATUS:-}" ] && echo "load ${load} >= ${max_load}" > "$MOSO_CHUNK_STATUS"
      exit "$busy"
    fi
    export MOSO_BENCH_MAX_LOAD="$max_load"
  fi
  export MOSO_BENCH_LOCK="$lock"
  exec node "$here/journeys.mjs" --out "$base" "$@"
fi

base="${1:?output base path}"
for name in MOSO_PROD_GATE MOSO_PROD_WINDOWS MOSO_OWNER_SESSION; do
  if [ -z "${!name:-}" ]; then
    echo "${name} is not set; production steps would never run. See the header of this script." >&2
    exit 2
  fi
done
case "$lab_queue" in
  lockf) ;;
  *) if ! command -v "$lab_queue" >/dev/null; then
       echo "${lab_queue} not found; on a machine without the VELOCITY lab queue set LAB_QUEUE=lockf." >&2
       exit 2
     fi ;;
esac
status_file="$(mktemp -t moso-chunk-status)"
export MOSO_CHUNK_STATUS="$status_file"
requeue=()

# done, provisional or todo for one chunk (run, profiles, steps).
chunk_state() {
  node -e '
    const fs = require("fs");
    const [base, run, profiles, steps] = process.argv.slice(1);
    const has = file => fs.existsSync(file) && fs.readFileSync(file, "utf8").split("\n").filter(Boolean).map(JSON.parse)
      .some(c => c.run_offset === Number(run) && c.profiles.join(",") === profiles && c.steps.join(",") === steps);
    console.log(has(`${base}.chunks.ndjson`) ? "done" : has(`${base}.provisional.ndjson`) ? "provisional" : "todo");
  ' "$base" "$1" "$2" "$3"
}

# chunk RUN PROFILES STEPS [retake]
chunk() {
  local run="$1" profiles="$2" steps="$3" mode="${4:-main}" tries=0 rc state reason
  state="$(chunk_state "$run" "$profiles" "$steps")"
  [ "$state" = done ] && return
  if [ "$state" = provisional ] && [ "$mode" = main ]; then
    [ "$run" -ge "$warmup_runs" ] && requeue+=("$run $profiles $steps")
    return
  fi
  while :; do
    if [ "$lab_queue" = lockf ]; then
      /usr/bin/lockf -k "$lock" "$self" __chunk "$base" --run-offset "$run" --runs 1 --profiles "$profiles" --steps "$steps"
    else
      "$lab_queue" competitors "$chunk_max_minutes" -- "$self" __chunk "$base" --run-offset "$run" --runs 1 --profiles "$profiles" --steps "$steps"
    fi
    rc=$?
    [ "$rc" -eq "$busy" ] || break
    tries=$((tries + 1))
    reason="$(cat "$status_file" 2>/dev/null)"
    if [ $((tries % 40)) -eq 1 ]; then
      echo "$(date '+%H:%M:%S %Z') waiting (${reason}) before chunk: run ${run} ${profiles} ${steps}" >&2
    fi
    case "$reason" in
      night*) sleep 300 ;;
      *) sleep 15 ;;
    esac
  done
  case "$rc" in
    0) ;;
    "$provisional")
      if [ "$run" -ge "$warmup_runs" ]; then
        requeue+=("$run $profiles $steps")
        echo "$(date '+%H:%M:%S %Z') PROVISIONAL, queued for a retake: run ${run} ${profiles} ${steps}" >&2
      fi ;;
    "$stopped")
      echo "$(date '+%H:%M:%S %Z') STOPPED: production auto-pause during chunk: run ${run} ${profiles} ${steps}" >&2
      exit "$stopped" ;;
    *) echo "$(date '+%H:%M:%S %Z') chunk failed (exit ${rc}): run ${run} ${profiles} ${steps}" >&2 ;;
  esac
  sleep "$gap"
}

for ((run = start_run; run < runs; run++)); do
  chunk "$run" mobile home,list
  chunk "$run" mobile detail,location
  chunk "$run" mobile search
  chunk "$run" desktop home,list,detail
  chunk "$run" desktop location,search
done

for ((round = 1; round <= retake_rounds; round++)); do
  [ "${#requeue[@]}" -eq 0 ] && break
  pending=("${requeue[@]}")
  requeue=()
  echo "$(date '+%H:%M:%S %Z') retake round ${round}: ${#pending[@]} provisional chunks" >&2
  for spec in "${pending[@]}"; do
    # shellcheck disable=SC2086
    chunk $spec retake
  done
done
if [ "${#requeue[@]}" -gt 0 ]; then
  echo "$(date '+%H:%M:%S %Z') still provisional after ${retake_rounds} retake rounds: ${requeue[*]}" >&2
fi
node "$here/journeys.mjs" --summarize "$base"
