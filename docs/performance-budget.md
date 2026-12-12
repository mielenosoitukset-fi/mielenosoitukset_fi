# Public performance budget

This page sets the targets for the real-user Web Vitals that the admin page
`/admin/analytics/` shows (see [web-vitals-rum.md](web-vitals-rum.md)). It also
records where the site stood on 29 November 2026 and what moved it.

## Targets

Google's "good" thresholds are judged at the 75th percentile of real visits
(<https://web.dev/articles/vitals>). We use them as the hard limit and add
stricter internal limits for the tail, because the tail is where slow phones
and bad networks show up.

| Metric | Google "good" (p75) | Our p75 goal | p95 limit | p99 limit |
| --- | ---: | ---: | ---: | ---: |
| TTFB | 800 ms | 400 ms | 1200 ms | 3000 ms |
| LCP | 2500 ms | 2000 ms | 4000 ms | 8000 ms |
| INP | 200 ms | 150 ms | 500 ms | 1000 ms |
| CLS | 0.1 | 0.05 | 0.25 | 0.5 |

The p95 limits are Google's "poor" boundaries (LCP 4 s, INP 500 ms, CLS 0.25):
more than five visits in a hundred should never be "poor". TTFB has no official
"poor" boundary below 1.8 s; 1200 ms is our own limit.

The admin table shows nearest-rank upper bounds from histogram buckets (50 ms
steps for times, 0.01 for CLS), so a value is never lower than the real one.
Read p95/p99 against the limits above; read the sample count first.

## Position on 29 November 2026

Averages and tail values from the admin performance explorer (7-day window).
The p75 column is not in that table; add it to the explorer before using it as
the release gate (see "Follow-ups").

| Page | TTFB avg / p95 | LCP avg / p95 | INP p95 | CLS avg / p95 |
| --- | ---: | ---: | ---: | ---: |
| Whole site | 393 / 1150 | 1389 / 4150 | 150 | 0.11 / 0.52 |
| `/` | 334 / 950 | 1164 / 3600 | 150 | 0.01 / 0.04 |
| `/demonstration/<id>` | 480 / 1350 | 1555 / 4950 | 150 | 0.14 / 0.40 |
| `/demonstrations` | 364 / 1050 | 1580 / 3950 | 200 | 0.20 / 0.66 |
| `/city/<city>` | 367 / 1100 | 1359 / 3800 | 150 | 0.14 / 0.56 |
| `/calendar/*` | 408 / 1200 | 1335 / 4150 | 100 | 0.10 / 0.49 |
| `/mielenosoitukset-tanaan` | 251 / 650 | 1030 / 2850 | 150 | 0.12 / 0.51 |
| `/cities` | 543 / 1300 | 1093 / 2400 | 250 | 0.23 / 0.55 |
| `/organization/<id>` | 717 / 1450 | 2180 / 4850 | 250 | 0.22 / 0.52 |
| `/tag/<tag>` | 763 / 1200 | 2737 / 4700 | 200 | 0.09 / 0.22 |
| `/submit` | 298 / 800 | 1188 / 2900 | 200 | 0.16 / 0.47 |

Over the p95 limit today:

- **CLS**: every page except `/` and `/tag/<tag>`. Worst are `/demonstrations`
  (0.66), `/city/<city>` (0.56), `/cities` (0.55), `/organization/<id>` (0.52).
- **LCP**: `/demonstration/<id>` (4950), `/organization/<id>` (4850),
  `/tag/<tag>` (4700), `/calendar/*` (4150), whole site (4150).
- **TTFB**: `/organization/<id>` (1450), `/demonstration/<id>` (1350),
  `/cities` (1300). `/tag/<tag>` has p50 850 ms, so its typical visit is slow.
- **p99**: `/demonstrations` LCP 30 s, a stuck-request outlier worth a look.

## What the measurements show

Measured on 29 November 2026 against the real React host, a mock API and
Chromium at 390 px width (reproduce with the steps in "How to measure").

1. The listing pages (`/demonstrations`, `/city/<city>`, `/tag/<tag>`) were
   client-rendered: the server sends an empty `#app`, so nothing paints until
   the JavaScript bundle has run. On a slow profile (150 ms latency, 200 kB/s,
   4x CPU slowdown) first paint took 4.7 s. This, not the API, dominates LCP.
2. Layout shift on those pages came from two sources: the mobile filter block
   collapsed only after hydration (the results jumped up 268 px), and the footer
   sat in the first screen while the route chunk loaded, then dropped out of it
   when the cards rendered. Locally the CLS of `/demonstrations` went from 0.64
   to 0 after the fix in the same pull request as this page.
   Fix, same pull request series: the host now renders the shell and the first
   page of results on the server and the browser hydrates it. Same slow
   profile: first paint and LCP 4.7 s to 2.15 s (listing, city); locally
   448 ms to 136 ms. No hydration errors in the console; CLS stays 0.
3. Making `style.css`, Font Awesome and Bootstrap render-blocking instead of
   `preload`-then-swap changed neither CLS nor first paint on the slow profile,
   so it was not shipped. Do not retry it without new evidence.
4. The zone served about 290k requests in the 48 hours to 29 November
   (UTC). About 39% (four URLs) was OliviaOS polling Hallinto meetings through
   `hallinto.mielenosoitukset.fi`, in bursts of up to 26k requests an hour on
   27-28 November. OliviaOS added a 60-second cache for each group's meeting
   list on 28 November (15:22 Helsinki time); since the evening of 28 November
   the rate is 10-250 requests an hour. It never affected visitors' TTFB, but
   it hid the real traffic in Cloudflare analytics: read analytics from 29
   November onwards, or filter out `hallinto.mielenosoitukset.fi`.

## Origin measurements (29 November 2026, Helsinki 14:10-14:14, read-only)

Taken on moso-prod by the ops session. Apache `%D` over the 24 hours before:
38,292 requests, p50 3 ms, p95 8 ms, p99 13 ms. Per family p99: `/` 11 ms,
`/demonstrations` 21, `/demonstration/*` 11, `/city/*` 14, `/tag/*` 13,
`/organization/*` 15, `/calendar/*` 16, `/api/*` 14 ms. Nine requests took over
500 ms, three of them in the minute Flask restarted. Twenty sequential curls
on the host: Go API 0.5-1.0 ms median, React host pages 0.8-1.1 ms median.
`/api/session` through Cloudflare: 38-103 ms (median 51 ms, 28 ms after TLS).
Load 0.3-1.4 on 8 CPUs, no swap, CPU steal 0-2%.

What this means:

- The origin is not the cause of the browser TTFB tail (p95 1150 ms, p99
  3800 ms). The time is spent before the request reaches Apache: DNS, TLS,
  the Cloudflare edge. This matches the 27 November Helsinki edge delay in
  `incidents/2026-11-27-edge-slow/`. Changing the React host or the Go API will
  not move TTFB. Do not spend effort on a session/data "waterfall" in the host.
- LCP is therefore dominated by what the browser does after the document
  arrives: download and run the bundle, render, then fetch results.
- Not checked: mongod slow-query lines (log is root-only), per-request Go API
  duration (not logged), Flask session at the origin (socket is not readable
  by the ops user). Cookie visitors call Flask on every page; cookieless ones
  reuse a cached anonymous session, so these timings understate them.
- 51% of `/demonstration/*` requests (1315 of 2572) and 30% of `/calendar/*`
  are 404. Probably crawlers and old links; worth a separate look at cache
  rules, since 404s are not cached by the "Cache demonstrations" rule.

## Cloudflare settings (read on 29 November 2026, nothing changed)

Free plan. Already on: HTTP/3, HTTP/2, 0-RTT, Early Hints, Brotli, TLS 1.3,
ECH, IPv6, tiered cache (smart topology). Off by design or unavailable:
Argo (paid), Polish, minify, Rocket Loader. Cache level is aggressive; the
"Cache demonstrations" rule respects origin headers, so HTML is cached only
when the origin sends `Cache-Control`.

- There is no missing transport setting to switch on; the edge delay in the
  November incident was inside Cloudflare, before the request reached us.
- Edge-caching anonymous HTML would not remove that delay (it sits between the
  visitor and the edge) and the host embeds session state in the document, so
  it needs a cookie bypass and purge on every demonstration change. Treat it as
  a separate design, not a quick setting.
- Caching 404s briefly (a status-code edge TTL in a cache rule) is safe and
  would absorb the crawler 404s on `/demonstration/*` and `/calendar/*`.

## Order of work

1. CLS on listing pages (done); then `/cities`,
   `/organization/<id>`, `/calendar/*`, `/demonstration/<id>`.
2. LCP: server-rendered shell and first results on the listing routes (done
   for `/demonstrations`, `/city/*`, `/tag/*`); next the front page, today,
   organization, cities and calendar routes.
3. TTFB: origin is fast (see above); work with Cloudflare instead (edge slowness
   ticket, HTML caching for anonymous visitors where safe).
4. p99 of `/demonstrations`: find the 30 s requests.

## How to measure

The browser probe used for this page lives outside the repository. In short:
build the host with `npm run app:build` and start it against a mock API (the host
refuses to start without `PUBLIC_API_BASE`, and must never read the production API
in a measurement):

```sh
STATIC_DIR=mielenosoitukset_fi/static \
PUBLIC_API_BASE=<mock>/api PUBLIC_API_LOCAL=<mock>/api \
FLASK_API_ORIGIN=<mock> node frontend/server.mjs
```

Then open each route in Chromium
at 390 px, register a `layout-shift` and `largest-contentful-paint`
`PerformanceObserver` before load, scroll once, and read the totals. Always
compare a build of `main` with the change under test, and never quote a single
run as a result.

## Follow-ups

- Add a p75 column to the admin performance explorer so the Google threshold
  can be read directly.
- A release gate that fails when a page's p75 or p95 passes the table above
  needs a stable data source; the RUM histograms are in production only. A
  browser CLS check in CI against the React host is possible (the probe above)
  and would catch shifts before release.
