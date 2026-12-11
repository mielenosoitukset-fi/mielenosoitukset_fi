# Resilience under traffic spikes

VELOCITY lane `load`, 2026-12-11. This file is about how the public site behaves
when a major demonstration brings a traffic spike: what fails first, and
whether overload and faults degrade in a controlled way. The tools are in
[scripts/perf/load](../../../scripts/perf/load/README.md).

This public file gives no request rates, load multiples, ramp steps, saturation
points, hardware or production sizing. Those stay in the maintainers' private
notes.

**Labels.** Every result carries labels and its sample size n:

- **LAB**: measured on a local loopback stack, not on production.
- **PROVISIONAL**: too few runs or too noisy a host for a firm conclusion; the
  direction is consistent, the size is indicative.
- **VALID**: repeated, interleaved runs on a quiet host, with the effect larger
  than the run-to-run spread.

## Summary

- **Database faults, lockdown gate** (LAB, PROVISIONAL, n=2 per arm): with the
  change in #1681, a slow or unreachable database no longer adds its delay to
  every public page. #1684 does the same for Flask.
- **Static files** (LAB, PROVISIONAL, n=8 fault runs) were unaffected by
  database faults.
- **Open gaps**: some paths do not yet degrade cleanly under database faults.
  Their detail is kept in the maintainers' private notes until the fixes land.
- **Not yet measured**: ramps to saturation, bursts, cold-cache bursts, writes
  and cache invalidation under load, Redis and Flask faults. Results follow in
  a later change.

## 1. Workload

Source: 14 days of origin access logs (27 November to 11 December 2026,
Helsinki time) and Cloudflare's daily zone analytics, read-only and aggregated.
No IP address, query string or rare user agent was printed or stored, and
nothing was run that loads the production database.

- **The origin is idle most of the time.** Traffic comes in short bursts.
  Page views are not concurrency.
- **Most origin requests are not pages.** A page view also brings static
  files, analytics beacons and, for signed-in users, the notification poll.
  Flask revalidates the static files because `/static/` is served with
  `Cache-Control: no-cache`. App bundle files almost never reach the origin,
  and the page server's API reads go over loopback.
- **Bots are most of the origin traffic.** A calendar crawl makes up almost all
  calendar requests.
- **Signed-in share.** Access logs carry no cookie field, so the share of pages
  with a session cookie cannot be measured from them. Since #1623 only Flask's
  session cookie makes the page server ask Flask for the session.
  `run.py --cookie-share` sets the share for a run.

The scenarios built from this workload (rates, mixes and ramp steps) and the
workload figures themselves are kept outside the repository;
`scripts/perf/load/scenarios.example.json` shows the format with neutral
placeholder numbers in every field.

## 2. Test set-up

The local stack (`scripts/perf/load/stack.py`) runs the deployment's processes
on loopback: the Node page server, the Go API with its Redis response cache,
Flask under Gunicorn (eventlet) on a Unix socket, MongoDB and Redis,
and optionally an Apache front using the repository's routing include. A
synthetic, deterministic dataset is seeded. Fault proxies in front of MongoDB
and of the Flask socket add latency or refuse connections on command.

`loadgen` is an open-model generator. Arrivals are a seeded Poisson process at
the configured rate, so a slow server cannot slow the generator down, and
latency is measured from the scheduled send time. Healthy means essential pages
fail at most 1 % and answer within 1 s at p95 in every second. Essential pages
are the home, listing, detail, city, tag, today, calendar and organisation
pages, plus the listing and detail API reads.

How the lab differs from production:

- There is no edge: no Cloudflare cache, TLS or edge protections, so every
  request reaches the origin.
- The data is synthetic.
- The hardware is different; the local machine answers the hot paths faster
  per request.
- The machine was shared with other lanes' benchmarks. Every run records the
  host load, each scenario runs alone through the machine's queue for timing
  runs, and baseline and candidate runs are interleaved.

## 3. Results

Values are the median, over a phase's seconds, of each second's p95, with the
first 2 s of each phase skipped. All runs in a comparison used the same offered
load. Raw run records are kept outside the repository.

### Database slow or down: lockdown gate A/B (LAB, PROVISIONAL)

The baseline is the gate as it was; the candidate is the gate from #1681 and
#1684, which follows the lockdown rule in [docs/decisions.md](../../decisions.md)
(approved 18.11.2026). With the candidate, essential pages no longer wait for a
slow or unreachable database. Lockdown behaviour under database faults is
security-relevant, so the figures and fault scenarios are kept in the
maintainers' private notes.

### How degradation looks (LAB, PROVISIONAL, n=8 fault runs across both arms)

- **Static files** (CSS, JavaScript, icons, revalidations) kept a p95 of 3 to
  4 ms with no failures through every database fault.
- **Other paths** do not yet degrade cleanly under database faults. Their
  detail, and the proposed fixes, are kept in the maintainers' private notes
  until the fixes land.
- **Restarts.** After a restart, the harness treats any HTTP answer as
  "serving".
