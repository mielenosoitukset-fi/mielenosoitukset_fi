#!/bin/bash
# Full competitor benchmark as chunks of about ten minutes, run in batches
# through the mission's first-come-first-served lab queue (`velocity-lab-run`,
# which takes /tmp/moso-velocity-bench.lock), so lab runs on the shared
# lab machine never overlap (VELOCITY rule: one browser at a time, no direct
# lockf on the lab lock). On a machine without the queue, LAB_QUEUE=lockf runs
# each batch under a plain `lockf -k` on the lock instead.
#
#   MOSO_PROD_GATE=... MOSO_PROD_WINDOWS=... MOSO_OWNER_SESSION=... \
#     scripts/perf/competitors/run-chunks.sh <output base path without extension>
#
# The three variables name the private production-testing gate file and
# test-window ledger and the session that owns the run; journeys.mjs makes no
# production request without them (prod-guard.mjs).
#
# One queue turn (BATCH_MAX_MINUTES, default 45, the queue's limit) runs up to
# BATCH_CHUNKS chunks (default 10) one after another. A chunk starts only while
# at least 16 minutes of the turn remain: chunks take about 6 to 9 minutes and
# the production guard ends a chunk itself at 15. Each chunk keeps its own
# production gate check and its own start and end records in the ledger.
#
# journeys.mjs releases the lock without measuring when the production gate is
# closed or it is night in Helsinki (22:00-10:00); the driver then tries again
# later (15 s, or 5 minutes at night), for as long as it takes. If production
# shows trouble (challenge, 403, 429, 5xx, failed load, slow TTFB, changed
# address, overrun), journeys.mjs exits 82 and the driver stops for good.
#
# A chunk whose samples ran on a busy machine (1-minute load p50 above the CPU
# count) is provisional: journeys.mjs keeps its samples apart. After every
# chunk has been taken once, each provisional chunk is taken again at most
# RETAKE_ROUNDS times (default 1), on this machine, and only while the 1-minute
# load is RETAKE_MAX_LOAD or lower (default set in this script): until then the
# driver waits outside the queue, through the night stop if need be. Chunks
# still provisional after their retake stay provisional in the results.
# Provisional chunks of the warm-up run are not taken again; its samples are
# left out of the statistics anyway.
#
# Before it queues for a turn, the driver also waits outside the queue while
# it is night in Helsinki (or the night stop would begin within a chunk's
# planned length) and while the production gate is closed, so it does not take
# queue turns that could not measure.
# MAX_LOAD, when set, also keeps a chunk from starting at or above that
# 1-minute load.
#
# The driver decides what to run from the result files alone, so after a stop
# it is started again with the same arguments. RUNS (default 16: the first run
# is the warm-up the mission harness leaves out of the statistics) and
# START_RUN (default 0) choose the runs; GAP (default 10) is the pause outside
# the queue between turns.
set -u
self="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
here="$(dirname "$self")"
lock="${MOSO_BENCH_LOCK:-/tmp/moso-velocity-bench.lock}"
runs="${RUNS:-16}"
start_run="${START_RUN:-0}"
gap="${GAP:-10}"
warmup_runs="${WARMUP_RUNS:-1}"
retake_rounds="${RETAKE_ROUNDS:-1}"
retake_max_load="${RETAKE_MAX_LOAD:-$(sysctl -n hw.ncpu)}"
max_load="${MAX_LOAD:-}"
lab_queue="${LAB_QUEUE:-velocity-lab-run}"
batch_max_minutes="${BATCH_MAX_MINUTES:-45}"
batch_chunks="${BATCH_CHUNKS:-10}"
chunk_need_minutes=16
busy=80
stopped=82

# One chunk under the lab lock. Kept for single chunks run by hand.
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

# Several chunks ("run profiles steps") under one hold of the lab lock; mode
# is "todo" or "retake".
if [ "${1:-}" = "__batch" ]; then
  shift
  base="$1"
  limit_minutes="$2"
  mode="$3"
  shift 3
  started="$(date +%s)"
  for spec in "$@"; do
    if [ $(( $(date +%s) - started + chunk_need_minutes * 60 )) -gt $(( limit_minutes * 60 )) ]; then
      echo "$(date '+%H:%M:%S %Z') turn nearly used up; the next chunk waits for the next turn" >&2
      break
    fi
    read -r run profiles steps <<< "$spec"
    if [ "$mode" = retake ]; then
      load="$(sysctl -n vm.loadavg | awk '{print $2}')"
      if ! awk -v l="$load" -v m="$retake_max_load" 'BEGIN { exit !(l <= m) }'; then
        [ -n "${MOSO_CHUNK_STATUS:-}" ] && echo "load ${load} > ${retake_max_load} before a retake" > "$MOSO_CHUNK_STATUS"
        exit "$busy"
      fi
    fi
    MOSO_BENCH_LOCK="$lock" "$self" __chunk "$base" --run-offset "$run" --runs 1 --profiles "$profiles" --steps "$steps"
    rc=$?
    case "$rc" in
      "$busy"|"$stopped") exit "$rc" ;;
      0|81) ;;
      *) echo "$(date '+%H:%M:%S %Z') chunk failed (exit ${rc}): run ${run} ${profiles} ${steps}" >&2 ;;
    esac
  done
  exit 0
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
list_file="$(mktemp -t moso-chunk-list)"

# Writes to list_file: a first line "todo", "retake" or "finished" and a
# progress count, then up to batch_chunks chunks ("run profiles steps").
next_chunks() {
  node -e '
    const fs = require("fs");
    const [base, startRun, runs, warmup, rounds, limit, out] = process.argv.slice(1);
    const SPECS = [["mobile", "home,list"], ["mobile", "detail,location"], ["mobile", "search"], ["desktop", "home,list,detail"], ["desktop", "location,search"]];
    const read = file => (fs.existsSync(file) ? fs.readFileSync(file, "utf8").split("\n").filter(Boolean).map(JSON.parse) : []);
    const key = c => `${c.run_offset} ${c.profiles.join(",")} ${c.steps.join(",")}`;
    const accepted = read(`${base}.chunks.ndjson`).map(key);
    const done = new Set(accepted);
    const tries = new Map();
    const provisional = read(`${base}.provisional.ndjson`).map(key);
    for (const k of provisional) tries.set(k, (tries.get(k) ?? 0) + 1);
    const all = [];
    for (let run = Number(startRun); run < Number(runs); run++) for (const [profiles, steps] of SPECS) all.push(`${run} ${profiles} ${steps}`);
    let kind = "todo";
    let list = all.filter(k => !done.has(k) && !tries.has(k));
    if (!list.length) {
      kind = "retake";
      list = all.filter(k => !done.has(k) && tries.has(k) && Number(k.split(" ")[0]) >= Number(warmup) && tries.get(k) <= Number(rounds));
    }
    if (!list.length) kind = "finished";
    const left = all.filter(k => !done.has(k) && tries.has(k) && Number(k.split(" ")[0]) >= Number(warmup));
    fs.writeFileSync(out, [`${kind} ${accepted.length + provisional.length}`, ...(kind === "finished" ? left.map(k => `still provisional after its retake: ${k}`) : list.slice(0, Number(limit)))].join("\n") + "\n");
  ' "$base" "$start_run" "$runs" "$warmup_runs" "$retake_rounds" "$batch_chunks" "$list_file"
}

# "<seconds> <reason>": how long to wait outside the queue before a turn, 0 when
# a turn can measure now.
ready_check() {
  node --input-type=module -e '
    import { readFileSync } from "node:fs";
    import { loadavg } from "node:os";
    import { pathToFileURL } from "node:url";
    const [guardFile, gateFile, kind, maxLoad] = process.argv.slice(1);
    const { nightInHelsinki, PLANNED_CHUNK_MS, RUN_OVER_MS } = await import(pathToFileURL(guardFile));
    const now = Date.now();
    if (nightInHelsinki(new Date(now)) || nightInHelsinki(new Date(now + PLANNED_CHUNK_MS + RUN_OVER_MS))) { console.log("300 night in Helsinki"); process.exit(0); }
    let gate = {};
    try { gate = JSON.parse(readFileSync(gateFile, "utf8")); } catch {}
    if (gate.open !== true) { console.log("60 production gate closed"); process.exit(0); }
    const load = loadavg()[0];
    if (kind === "retake" && load > Number(maxLoad)) { console.log(`300 load ${load.toFixed(2)} > ${maxLoad}, retakes wait for a quieter machine`); process.exit(0); }
    console.log("0 ok");
  ' "$here/prod-guard.mjs" "$MOSO_PROD_GATE" "$1" "$retake_max_load" 2>/dev/null || echo "60 readiness check failed"
}

stalls=0
tries=0
last_hold=""
while :; do
  next_chunks || { echo "could not read the results" >&2; exit 2; }
  read -r kind progress < "$list_file"
  if [ "$kind" = finished ]; then
    tail -n +2 "$list_file" >&2
    break
  fi
  read -r pause why <<< "$(ready_check "$kind")"
  if [ "${pause:-60}" -gt 0 ]; then
    [ "$why" != "$last_hold" ] && echo "$(date '+%H:%M:%S %Z') holding outside the queue: ${why}" >&2
    last_hold="$why"
    sleep "${pause:-60}"
    continue
  fi
  last_hold=""
  specs=()
  while IFS= read -r line; do specs+=("$line"); done < <(tail -n +2 "$list_file")
  [ "$kind" = retake ] && [ "$tries" -eq 0 ] && echo "$(date '+%H:%M:%S %Z') retaking provisional chunks: ${specs[*]}" >&2
  if [ "$lab_queue" = lockf ]; then
    /usr/bin/lockf -k "$lock" "$self" __batch "$base" "$batch_max_minutes" "$kind" "${specs[@]}"
  else
    "$lab_queue" competitors "$batch_max_minutes" -- "$self" __batch "$base" "$batch_max_minutes" "$kind" "${specs[@]}"
  fi
  rc=$?
  if [ "$rc" -eq "$busy" ]; then
    # Gate closed, night or high load: look at the results again (a chunk may
    # have finished earlier in this turn) and try again later.
    tries=$((tries + 1))
    reason="$(cat "$status_file" 2>/dev/null)"
    if [ $((tries % 40)) -eq 1 ]; then
      echo "$(date '+%H:%M:%S %Z') waiting (${reason}) before: ${specs[*]}" >&2
    fi
    case "$reason" in
      night*|load*) sleep 300 ;;
      *) sleep 15 ;;
    esac
    continue
  fi
  tries=0
  if [ "$rc" -eq "$stopped" ]; then
    echo "$(date '+%H:%M:%S %Z') STOPPED: production auto-pause" >&2
    exit "$stopped"
  fi
  [ "$rc" -eq 0 ] || echo "$(date '+%H:%M:%S %Z') turn failed (exit ${rc})" >&2
  next_chunks || { echo "could not read the results" >&2; exit 2; }
  read -r _ after < "$list_file"
  if [ "$after" -eq "$progress" ]; then
    stalls=$((stalls + 1))
    if [ "$stalls" -ge 3 ]; then
      echo "$(date '+%H:%M:%S %Z') chunk failed: three turns in a row recorded no chunk; stopping" >&2
      exit 3
    fi
  else
    stalls=0
  fi
  sleep "$gap"
done
node "$here/journeys.mjs" --summarize "$base"
