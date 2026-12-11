# Local origin-path load test

Handed from the VELOCITY TTFB lane to `velocity-load`; not reviewed yet.

Runs the React host, the Go public API, MongoDB and Redis on loopback with a
synthetic database (`seed.py`: 900 demonstrations, 40 organizations, no real
data) and a stub for the Flask session (`session.mjs`). `load.mjs` is an
open-loop generator: requests start on schedule whatever the answers do, and
latency counts from the scheduled start, so queueing is included. It refuses any
target that is not a loopback address.

```bash
npm run app:build
MONGO_URI=mongodb://127.0.0.1:27017 scripts/perf/local-load/run.sh /tmp/moso-load
```

Each run holds `/usr/bin/lockf -k /tmp/moso-velocity-bench.lock` and records the
host load average and CPU count in `host-load.txt`.

Known limits:

- Apache and Cloudflare are not in the path; the generator shares the machine
  with the servers.
- On macOS the listen backlog (`kern.ipc.somaxconn`, 128) turns an unbounded
  connection storm into client timeouts; the 10x run therefore caps the pool at
  256 connections (`MAX_SOCKETS`), close to the web server's proxy pool.
- The first results (11 Dec 2026) were taken while the machine was heavily
  loaded by other runs and are kept outside the repository as unverified.
