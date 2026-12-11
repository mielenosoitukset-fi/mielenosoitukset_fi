# Load and resilience tests

Tools for measuring how the public site behaves under traffic spikes during
major demonstrations, and for checking that overload degrades in a controlled
way. Results are in
[docs/performance/velocity/resilience.md](../../../docs/performance/velocity/resilience.md).

**Run these only against a local stack or a preview environment you started
yourself.** `loadgen` refuses every other target: it accepts Unix sockets,
loopback addresses, `localhost`, `*.localhost` and `*.test`, and `pr-<n>.*`
preview hosts only with `-allow-preview`. It always refuses the production
domains. Never point it at production or at a third party.

## Parts

| File | What it does |
| --- | --- |
| `loadgen/` | Open-model load generator in Go (standard library only). Each stream is a seeded Poisson arrival process at the configured rate, so latency is measured from the scheduled send time and a slow server cannot slow the generator down (no coordinated omission). Also a fault-injecting TCP/Unix-socket proxy (`loadgen proxy`) that adds latency or refuses connections on command. |
| `scenarios.json` | Request templates, traffic mixes and scenarios. The seed makes every run send the same sequence. |
| `seed.py` | Writes a deterministic synthetic dataset with production's shape (650 demonstrations of about 2.2 KB, 54 organisations, recommended items, lockdown documents, production indexes) into a local MongoDB. It refuses a non-local database. |
| `stack.py` | Starts and stops the local stack in the deployment's shape (`deploy/`): MongoDB, Redis, Flask under Gunicorn with five eventlet workers on a Unix socket, the Go API and the Node SSR host, with fault proxies in front of MongoDB and of the Flask socket. `start apache` adds an Apache front (event MPM) that uses the repository's routing include; `--apache-variant default` proxies to Flask without pool or timeout parameters, `bulkhead` caps and times out the Flask connections. |
| `run.py` | Runs scenarios: prepares cold caches, starts `loadgen`, fires the scripted actions (database delay or outage, Flask delay, Redis stop, process restarts, event writes, cache invalidations), samples CPU, memory, MongoDB and Redis every second and writes the result JSON with an analysis (healthy stages, first degraded stage, recovery time). |
| `workload/log_stats.sh` | Aggregates Apache access logs into per-minute, per-second and per-route counts and latency buckets. It prints no IP addresses, query strings or rare user agents and runs at the lowest CPU and IO priority. |
| `workload/analyze_workload.py` | Turns that output into percentiles, peaks and route mixes. |

## Running

Prerequisites: Go 1.24, Node with the built app (`npm ci && npm run app:build`),
`mongod`, `redis-server` and a Python environment with the Flask requirements
plus Gunicorn with eventlet (production uses Gunicorn 20.1 with eventlet 0.35;
locally Gunicorn 21.2 works with eventlet 0.35, newer Gunicorn has no eventlet
worker).

```bash
L=$(mktemp -d)
go build -C scripts/perf/load/loadgen -o "$L/loadgen" .
go build -C go-api -o "$L/api" .
python scripts/perf/load/stack.py up --workdir "$L/stack" --loadgen "$L/loadgen" --go-api "$L/api" --python "$(which python)"
python scripts/perf/load/run.py --workdir "$L/stack" --out "$L/results" --scenario peak_measured --scenario burst
python scripts/perf/load/stack.py down --workdir "$L/stack"
```

`stack.py restart go --go-api <binary>` and `stack.py restart node
--node-gate-wait-ms <ms>` switch one component for an A/B comparison.
`run.py --cookie-share 0.3` overrides the share of requests that carry a cookie.
`run.py --via-apache` sends the page, Flask and API traffic through the Apache
front instead of straight to the processes.

`go test ./...` in `loadgen/` tests the target check and the histogram; CI does
not run it, so run it after changing the generator.

On a shared machine, run each scenario under the machine's queue for timing
runs, or give `--lock <file>` (or `PERF_BENCH_LOCK`) so the run takes that
lock per scenario and waits `--lock-yield` seconds outside it between
scenarios, letting other timing runs in. `--max-load N` waits, before each scenario,
until the one-minute load average is below N. Every sample records the load
average; compare arms only when they ran interleaved under similar load.

## Units

One human page view is about 8.6 requests at the origin: the HTML, about six
static files that Flask revalidates, the analytics beacons and occasional API
calls. The human streams in `scenarios.json` are scaled in requests per second;
`peak_measured` is 34.4 requests per second, about four page views per second,
which is the estimated busiest minute in the last 90 days. `peak_x3` and
`peak_x10` multiply the human part only; crawlers are modelled separately.
