# Load and resilience tests

Tools for measuring how the public site behaves under traffic spikes during
major demonstrations, and for checking that overload degrades in a controlled
way. Results are in
[docs/performance/velocity/resilience.md](../../../docs/performance/velocity/resilience.md).

**Run these only against a local stack.** `loadgen` refuses every target that
is not this machine: it accepts Unix sockets, loopback addresses, `localhost`,
`*.localhost` and `*.test`, and it refuses `mielenosoitukset.fi` and every name
under it whatever the case or trailing dot. Every connection it or its fault
proxy opens is checked again when it connects, after name resolution, and
refused unless the address is loopback or a Unix socket. Request paths must
start with `/`. Never point it at production, a preview or a third party.

Work directories and results must be outside every git repository and work
tree (checked with git, so letter-case variants and other checkouts count);
`*.run.json` and `*.loadgen.json` are ignored by git as a second line.

## Parts

| File | What it does |
| --- | --- |
| `loadgen/` | Open-model load generator in Go (standard library only). Each stream is a seeded Poisson arrival process at the configured rate, so latency is measured from the scheduled send time and a slow server cannot slow the generator down (no coordinated omission). Also a fault-injecting TCP/Unix-socket proxy (`loadgen proxy`) that adds latency or refuses connections on command. The proxy listens on and forwards to loopback or Unix sockets only; at a Unix socket path it replaces only a stale socket and refuses to start over any other file. Its control endpoint changes faults only on a POST carrying the stack's random token (`LOADGEN_CONTROL_TOKEN`), so a web page open on the same machine cannot switch them. |
| `scenarios.example.json` | The scenario format: request templates, traffic mixes and scenarios, with neutral placeholder numbers throughout (rates, mix weights, client counts, hot share, cookie share). The scenarios built from the measured production workload are kept outside the repository and given with `run.py --config` (or `LOAD_SCENARIOS`). |
| `seed.py` | Writes a deterministic synthetic dataset into a local MongoDB, dropping the seeded collections first. Every host in the URI must be on this machine; `mongodb+srv` and replica sets are refused; only the `directConnection`, `serverSelectionTimeoutMS` and `connectTimeoutMS` URI options are accepted; the client connects directly; and it writes only to a database named `moso_load` or `moso_load_<suffix>`. Before dropping anything it requires the server to report a data directory inside the stack's work directory (`--workdir`). |
| `stack.py` | Starts and stops the local stack in the deployment's shape (`deploy/`): MongoDB, Redis, Flask under Gunicorn (eventlet) on a Unix socket, the Go API and the Node SSR host, with fault proxies in front of MongoDB and of the Flask socket. `start apache` adds an Apache front (event MPM) that uses the repository's routing include. Process settings and Apache variants come from a JSON profile (`--profile` or `LOAD_PROFILE`); without one, small neutral defaults apply. A profile only sizes processes: `go_env` accepts Go runtime sizing variables, `gunicorn_args` accepts sizing and timeout options, both with whole numbers, and Apache directives (MPM and timeout settings) and ProxyPass parameters come from fixed allowlists in `stack.py`; the kit's own addresses and settings always win, and an error names the setting but never its value. Processes start with a minimal environment (`PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `USER`) plus the kit's variables. A component does not start while another process answers on one of its ports. The work directory must be outside every git work tree for every command except `down`, `stop` and `status`, which act only on the recorded state. The state file is owner-only and saved as soon as each process is spawned. Before stopping a process group, it checks that the process ID still belongs to the process it started. |
| `run.py` | Runs scenarios: prepares cold caches, starts `loadgen`, fires the scripted actions (database delay or outage, Flask delay, Redis stop, process restarts, event writes, cache invalidations), samples CPU, memory, MongoDB and Redis every second and writes the result JSON with an analysis (healthy stages, first degraded stage, recovery time). It refuses a work or output directory inside the repository, so results never end up in a commit. Before flushing Redis or writing events it checks that the server on the port is this stack's (Redis by its working directory, MongoDB by its data directory). Scenario names must be plain file names, and it never writes a result through a symbolic link. HTTP requests to the stack ignore proxy settings and refuse redirects. |

`seed.py` and `run.py` open their MongoDB clients through the app's audited factory
(`mielenosoitukset_fi.utils.audit_trail.mongo_client`), so the kit's writes are audited as the
app's are: each one also adds an audit record to the lab database. `seed.py` checks the URI
before it opens the client, so the audit client goes to the same local server.

## Running

Prerequisites: Go, Node with the built app (`npm ci && npm run app:build`),
`mongod`, `redis-server`, and a Python environment with the Flask requirements
plus Gunicorn and eventlet. Apache (`httpd`) only for the Apache front.

```bash
L=$(mktemp -d)
go build -C scripts/perf/load/loadgen -o "$L/loadgen" .
go build -C go-api -o "$L/api" .
python scripts/perf/load/stack.py up --workdir "$L/stack" --loadgen "$L/loadgen" --go-api "$L/api" --python "$(which python)"
python scripts/perf/load/run.py --workdir "$L/stack" --out "$L/results" --scenario busy --scenario burst
python scripts/perf/load/stack.py down --workdir "$L/stack"
```

The work directory must belong to the current user and must not be writable by
group or others (a directory from `mktemp -d` qualifies). The state file and the
files the kit generates in it are opened without following symbolic links and
must be regular files owned by the current user with one name only (a file with
a second hard link is refused). `down`, `stop` and `restart` signal a process
only when its start time, its process group and its command line, as `ps`
reports it, match what the state recorded when the process was started and
again when it was ready (a program may retitle itself while it starts).
Otherwise the process is left running, its ID is printed, and it stays in the
state file under `refused` (and in the `status` output on stderr) until it has
exited.

`run.py --out` follows the same rule as the work directory: it is created with
mode 0700, and an existing directory must be yours and closed to group and
others. Result files are written only as regular files of yours with one name,
set to mode 0600; the load generator writes its raw result to a new file next
to the final name and renames it, so a link planted at the final name is
replaced and never written through. Keep the work and results directories
under a private directory of your own (`mktemp -d`), not in a shared one such
as `/tmp` itself.

Work directories made by an earlier version of `stack.py` have no recorded
command lines, so `down` and `stop` stop nothing there: check each process in
its `state.json` with `ps`, and stop it by hand. Their Redis also runs without
the `redis-data` directory, so `run.py` refuses to flush it until Redis is
restarted.

`stack.py restart go --go-api <binary>` and `stack.py restart node
--node-gate-wait-ms <ms>` switch one component for an A/B comparison.
`stack.py restart apache --apache-variant <name>` switches the Apache front to
another variant from the profile. `run.py --via-apache` sends the page, Flask
and API traffic through the Apache front. `run.py --cookie-share 0.5`
overrides the share of requests that carry a cookie.

`go test ./...` in `loadgen/` tests the target and upstream checks, the control
endpoint and the histogram. CI does not run it, so run it after changing the
generator. `tests/test_perf_load_guards.py` tests the Python guards and runs in
CI.

On a shared machine, run each scenario under the machine's queue for timing
runs, or give `--lock <file>` (or `PERF_BENCH_LOCK`) so the run takes that lock
per scenario. Every sample records how busy the host was; compare arms only
when they ran interleaved under similar conditions.
