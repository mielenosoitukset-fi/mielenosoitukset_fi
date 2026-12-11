# Resilience under traffic spikes

VELOCITY lane `load`, 2026-12-11. This file is about how the public site behaves
when a major demonstration brings a traffic spike: what saturates first, and
whether overload degrades in a controlled way. The tools
are in [scripts/perf/load](../../../scripts/perf/load/README.md); the
experiment records are `experiments/20261211-load-*.json`.

This public file records what saturates first and how overload degrades. It
does not record the request rates or multiples at which a component saturates;
those are kept in the maintainers' notes.

**Summary so far.**

- With the lockdown gate fix (#1681), a slow or unreachable database no longer
  adds its delay to every public page: essential-page p95 under a database
  fault fell from the delay itself (capped at about 1 s) to 50 to 600 ms.
- Static files are unaffected by database faults.
- Two degradation gaps remain open. Detail and organisation pages answer 503
  for items that are not cached when the database is slower than 1.5 s or
  down. Optional work (analytics beacons, the notification poll) waits up to
  its client's timeout instead of failing fast. See section 3.
- Capacity ramps, bursts, writes and cache invalidation under load, Redis and
  Flask faults and the Apache cascade test are still running; their results
  follow in a later change.

## 1. Real workload

Sources, all read-only and aggregate: 14 days of origin access logs (27
November to 11 December 2026, Helsinki time), Cloudflare's daily zone
analytics for the last 90 days and the site's own page-view counts. No IP
address, query string or rare user agent was printed or stored
(`scripts/perf/load/workload/log_stats.sh`). Nothing was run that loads the
production database.

**Origin traffic is small and bursty.** Per minute, all origin requests have a
median of 38 and a 99th percentile of 334; the maximum (1,761) was a crawler
that renders JavaScript. Browser traffic alone: median 6, p99 200 per minute.
Per second: median 2, p99 24, p99.9 37. Requests in flight at the origin
(Little's law from the logged durations) average 0.002 at the median minute and
1.8 at the worst minute: the origin is idle almost all the time.

**Pages are a small share of origin requests.** Browser HTML at the origin has
a median of 2 and a p99 of 11 page views per minute (busiest minute 82). Each
page view brings about 8.6 origin requests: the HTML, about six static files
that Flask revalidates (`/static/` is served by Flask with `Cache-Control:
no-cache`, so a returning browser sends a conditional request for each; 114,000
of the 483,000 static requests in the window were 304 answers), the analytics
beacons (about 62 Web Vitals reports, 18 page views and 7 event views per 100
pages) and, for signed-in users, the notification poll. App bundle files almost
never reach the origin; Cloudflare serves them. Browsers rarely call the public
API directly; the page server's API reads go over loopback and are not logged.

**Bots are most of the origin traffic.** The median minute has 21 bot requests;
a calendar crawl accounts for 270,000 of 277,000 calendar requests in the
window.

**The historical peak.** Cloudflare's daily figures put the busiest period on
21 to 23 October 2026: 26,000 to 30,000 unique visitors a day against a usual
3,000 to 5,000 (Independence Day, 6 December: 5,200). On those days the busiest
hour carried about 12 % of the day's page views. Taking the minute-to-hour
shape of 6 December (the busiest minute was 4.75 times the hourly average)
gives about **4 page views per second at the busiest minute**, or 34 origin
requests per second with the mix above. This is the `peak_measured` scenario;
`peak_x3` and `peak_x10` multiply the browser part only and keep crawlers at
their own p99 minute (5 requests per second). Page views are not concurrency:
at 4 page views per second and the measured origin times, fewer than one
request is in flight on average.

**Signed-in share.** Access logs carry no cookie field, so the share of pages
with a session cookie cannot be measured from them. Before #1623 any cookie
(including Cloudflare's own) made the page server ask Flask for the session;
since then only Flask's session cookie does. The scenarios set the cookie
share with `run.py --cookie-share` instead of assuming one value. Since a cookie
other than Flask's no longer costs a Flask call, this report does not sweep it.

## 2. Test set-up

The stack runs locally in production's shape (`scripts/perf/load/stack.py`):
Node page server (one process), Go API (`GOMAXPROCS=8`, Redis response cache,
MongoDB pool of 20), Flask under Gunicorn with five eventlet workers on a Unix
socket with Flask-Limiter storing counters in MongoDB, MongoDB and Redis
without persistence. A synthetic, deterministic dataset with
production's shape (650 demonstrations, 54 organisations) is seeded. Fault
proxies in front of MongoDB and of the Flask socket add latency or refuse
connections on command. For the cascade test a local Apache (event MPM) uses
the repository's own routing include with stock worker and timeout settings.

`loadgen` is an open-model generator: arrivals are a seeded Poisson process at
the configured rate, so a slow server cannot slow the generator down and
latency is measured from the scheduled send time. Healthy means essential pages
(home, listings, detail, calendar) fail at most 1 % and answer within 1 s at
p95 in every second.

**How it differs from production.**

| | Production | Local |
| --- | --- | --- |
| CPU | 8 vCPU (Zen 2, 2019) | 18 cores (Apple M5 Pro), shared with other work |
| Memory | 16 GB | 48 GB |
| Network | Cloudflare and TLS in front, Apache | loopback; Apache only in the cascade test |
| Edge cache | Cloudflare caches anonymous `GET /` for 60 s | none: every request reaches the origin |
| Gunicorn | 20.1 (Debian) | 21.2 (20.1 does not start with eventlet 0.35 outside Debian's patches) |
| Data | real | synthetic, same counts and sizes |
| Rate limiting | Apache `mod_evasive` plus Flask-Limiter | Flask-Limiter only; client addresses spread over documentation ranges |

Calibration: production's median origin times under real traffic are 3 ms
for the home page, 4 ms for a detail page and 10 ms for a listing; locally,
under the same mix, they are about 1, 2 and 2 ms. The local machine is
therefore about 2 to 4 times faster per request on these paths, and local
throughput figures are divided by 3 for a production estimate (an estimate,
not a measurement: production's vCPUs are SMT threads of an older core). Because the
machine was shared with other lanes' browser benchmarks (load average 20 to
100 on 18 cores during the runs), every run records the host load, each
scenario runs alone through the machine's queue for timing runs, and baseline
and candidate runs are interleaved.

## 3. Results

Values below are the median, over a phase's seconds, of each second's p95,
with the first 2 s of each phase skipped. All runs offered the measured mix at
three times the busiest measured minute. Raw run records are kept outside the
repository.

### Database slow or down (lockdown gate A/B)

Record: `experiments/20261211-load-lockdown-gate-slow-db.json`; change: #1681.
Baseline is the gate as it was, candidate the gate with a 50 ms wait budget.

| Fault | Essential p95, baseline | Essential p95, candidate |
| --- | --- | --- |
| Database 500 ms per operation | 505, 505 ms | 54, 280 ms |
| Database 1500 ms per operation | 958, 955 ms | 53, 589 ms |
| Database refusing connections | 1005, 1004 ms | 55, 614 ms |
| Database 3000 ms per operation | 784, 950 ms | 906, 514 ms |

At 3000 ms every status read times out in both arms, so there is no
difference. Recovery after the fault was immediate in every run. Essential
failure rates during the faults were 0 to 5.6 % in both arms, within
run-to-run noise. A restart of the Go API while every database operation
takes 1 s failed 0.2 to 2.5 % of essential requests during the restart in both
arms.

### How degradation looks

- **Static files** (CSS, JavaScript, icons, revalidations) kept a p95 of 3 to
  4 ms with no failures through every database fault.
- **Detail and organisation pages fail for items that are not cached.** When
  the database is slower than 1.5 s or unreachable, the React host's read for
  the page head fails (its timeout is 1.5 s) and the page answers 503: 1 to 9 %
  of the detail requests and up to a third of the 18 to 21 organisation
  requests over each fault run, in both arms. Cached items keep working. Open: serve the
  last good answer or a page shell instead of 503 (SSR and TTFB lanes).
- **Optional work does not shed.** The analytics beacons and the notification
  poll go through Flask and wait for the database: over a slow-database run,
  11 to 12 % of beacons hit the client's 10 s timeout and their p95 is 7 to
  8 s; over a database-outage run, 27 to 30 % time out. They should fail fast
  instead. A proposal with rollback is with the lane lead, not applied.
- **Go /health checks MongoDB** with a 1 s timeout, so it answers 503 while
  every database operation takes a second or more although the API still
  serves from cache. A deploy that waits for /health during a database slowdown
  would wait too. The harness now treats any HTTP answer as "serving" after a
  restart.
