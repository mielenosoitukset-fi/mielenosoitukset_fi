#!/usr/bin/env bash
# Local origin-path load test: React host + Go API + MongoDB + Redis on loopback,
# never production. Usage: scripts/perf/local-load/run.sh <work dir>
# Needs a production build (npm run app:build), a local mongod at $MONGO_URI
# and redis-server. Every timing run holds the shared bench lock so it does not
# overlap other lab timings on the same machine.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../../.." && pwd)
kit=$repo/scripts/perf/local-load
work=${1:?work directory}
mongo=${MONGO_URI:-mongodb://127.0.0.1:27017}
db=${LOAD_DB:-moso_loadtest}
python=${PYTHON:-python3}
lock=${BENCH_LOCK:-/tmp/moso-velocity-bench.lock}
mkdir -p "$work"
pids=()
cleanup() { for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; redis-cli -p 6390 shutdown nosave >/dev/null 2>&1 || true; }
trap cleanup EXIT

"$python" -I "$kit/seed.py" "$mongo" "$db"
"$python" -I "$kit/mixes.py" "$mongo" "$db" "$work"
(cd "$repo/go-api" && go build -o "$work/api" .)
redis-server --port 6390 --save '' --appendonly no --daemonize yes --logfile "$work/redis.log"

start_apps() {
  MONGODB_URI=$mongo MONGODB_DATABASE=$db PUBLIC_REDIS_URL=redis://127.0.0.1:6390/0 API_ADDR=127.0.0.1:8191 \
    "$work/api" > "$work/api.log" 2>&1 & api_pid=$!; pids+=("$api_pid")
  (cd "$repo" && NODE_ENV=production APP_ORIGIN=http://127.0.0.1:8190 PUBLIC_API_BASE=http://127.0.0.1:8191/api \
    PUBLIC_API_LOCAL=http://127.0.0.1:8191/api APP_ADDR=127.0.0.1 APP_PORT=8190 \
    SESSION_URL=http://127.0.0.1:8192/api/session SESSION_COOKIE_NAMES=session exec \
    node frontend/server.mjs > "$work/host.log" 2>&1) & host_pid=$!; pids+=("$host_pid")
  for _ in $(seq 50); do
    if nc -z 127.0.0.1 8190 2>/dev/null && nc -z 127.0.0.1 8191 2>/dev/null; then return; fi
    sleep 0.1
  done
  echo 'local stack did not start' >&2; return 1
}
node "$kit/session.mjs" & pids+=("$!")
start_apps

run() {
  local name=$1; shift
  echo "$(date -u +%FT%TZ) load=$(sysctl -n vm.loadavg 2>/dev/null || cat /proc/loadavg) cpus=$(getconf _NPROCESSORS_ONLN) $name" >> "$work/host-load.txt"
  /usr/bin/lockf -k "$lock" node "$kit/load.mjs" "$name" "$@"
  sleep 5
}
H=http://127.0.0.1:8190; A=http://127.0.0.1:8191
cd "$work"
run html-ordinary $H 1 60 mix-html.json res-html-ordinary.json
run html-peak-sustained $H 12 60 mix-html.json res-html-peak-sustained.json
run html-peak $H 60 10 mix-html.json res-html-peak.json
run html-3x $H 180 10 mix-html.json res-html-3x.json
MAX_SOCKETS=256 run html-10x $H 600 10 mix-html.json res-html-10x.json
run api-peak-1s $A 270 1 mix-api.json res-api-peak-1s.json
run api-peak-10s $A 60 10 mix-api.json res-api-peak-10s.json
run api-10x-spike $A 2700 1 mix-api.json res-api-10x-spike.json
# Cold caches: restart the host and the API with Redis flushed, then a burst of distinct pages.
kill "$host_pid" "$api_pid"; sleep 1
redis-cli -p 6390 FLUSHALL > /dev/null
start_apps
run cold-burst-200 $H 0 0 mix-burst.json res-cold-burst.json 200
run warm-burst-200 $H 0 0 mix-burst.json res-warm-burst.json 200
