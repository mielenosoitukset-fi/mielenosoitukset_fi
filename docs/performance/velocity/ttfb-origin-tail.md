# TTFB tail: origin, edge and population

Measured 11 December 2026, read-only. Sources: web server logs from 10 December
00:00 to 11 December 13:20 (Europe/Helsinki), Cloudflare request counts (24 hours,
7 days and 28 daily buckets), probes from Finland, and the browser beacon figures of
the VELOCITY baseline ([baseline.json](baseline.json)) and the RUM lane. No
production setting was changed. Aggregates only: no addresses, user agents or
identifiers.

Field TTFB over 28 days (browser beacons, `baseline.json`, `windows.28d.by_site.all`,
14 November to 11 December, n = 16,766, bucket upper bounds): p50 200 ms, p95
1,050 ms, p99 2,850 ms. Desktop beacons have the wider tail (n = 4,046: p95 1,350
ms, p99 3,900 ms) than mobile (n = 12,618: p95 900 ms, p99 2,600 ms).

## Bottom line

**The origin is not the cause of the 1–4 s tail.** *checked* Every public HTML
family had a web server processing time (`%D`) p99 of 24 ms or less on both days. Of
151,823 logged requests, none on a public page took a second or more; the only one
that did was an administrator analytics page (2.3 s). The host was idle (CPU idle
≥ 97.6%, steal ≤ 0.43%, iowait ≤ 0.22%, no accept-queue overflows and 2 listen
drops in 12 days of uptime, no worker timeouts).

The tail sits outside the origin. Candidate causes, each marked:

1. **Bad days inside the 28-day window.** *Counts checked, link to the beacon
   percentiles a guess.* Cloudflare counts of 5xx answers to visitors
   (`requestSource` eyeball, main host, all content types, UTC days, about-values
   from Cloudflare's adaptive data): about 140–560 a day on 14–18 November; about
   10,700 503s on 19–20 November (maintenance); about 150–200 a day on 21–22
   November; and about 3,600 origin connection errors (522 and 525) on 24 November.
   Since 25 November main-host HTML has been near clean: 0–34 5xx answers a day.
   Whether these days set the beacon p95/p99 was not measured:
   that needs the 28-day percentiles recomputed without 13–24 November. Prediction,
   not a measurement: the 28-day tail falls as those days leave the window.
2. **Automated traffic counted as desktop visitors.** *Checked for the crawler
   share; the share of distant human visitors is unknown.* The RUM lane found that
   most desktop beacons on `/tag`, `/organization` and `/calendar` come from the
   rendering stage of one search crawler (93%, 81% and 67% of desktop beacon
   visits), which loads pages in a desktop browser from one network outside
   Europe. Cloudflare counts for the same page families (10 December 12:00 to
   11 December 12:00 Helsinki time, visitor requests only, average sample interval
   1.01) agree. Of about 13,900 "desktop" HTML requests, all but about 720 carried a
   declared crawler user agent. Of the remaining requests with an ordinary browser
   user agent, which are the ones that run the page and send beacons, about 640
   (about 90%) carried exactly the renderer's user agent, about 70 came from 56
   other user agents abroad (people and scrapers that the logs cannot tell apart),
   and about 6 from Finland. A user agent match alone does not prove the source:
   some of these may be ordinary Linux desktops. Per the RUM lane, desktop TTFB p50 on these families is
   about 800 ms on days the crawler is heavy and about 250 ms on days it is light;
   a per-beacon exclusion is not possible because the stored beacons carry no client
   identity. Earlier versions of this note called this "a far-away desktop
   population"; that was mostly the crawler.
3. **Challenge pages.** *A challenge seen from Finland is checked; its share of the
   beacon tail and its cost are not measured.* When the Cloudflare security level is
   raised, some navigations, Finnish visitors included, get a challenge page first,
   which adds at least one extra round trip before the page.
4. **Redirect-first navigations and mobile last mile.** *Redirect counts checked;
   their share of the tail a guess.* 7.7% (154 of 2,007 page loads, 10 December)
   and 8.0% (60 of 752, 11 December to 13:20) of page loads by browser user agents
   started with a redirect (language switch 302, recurring occurrence 301, calendar
   308 without the trailing slash), each adding a full round trip. Mobile radio time
   is outside our control.

**No measurable cost from the session cookie.** In 20 + 20 interleaved requests from
Finland, a dummy cookie (which made the page server ask Flask for the session)
changed the median TTFB after TLS by 3.5 ms, 95% CI −30 to +30 ms (bootstrap of
the median difference, 10,000 resamples). No measurable cost: the CI upper limit,
about 30 ms, rules out the 160 ms that was suspected. The read is removed anyway in pull request #1623,
deployed on 11 December. A rerun after that deploy found a difference of −1.7 ms after
TLS, 95% CI −4.6 to +4.8 ms (see below).

## Origin time per page family

Web server `%D`, GET and HEAD, all statuses, 10 December (full day):

| Family | n | p50 ms | p95 ms | p99 ms | max ms | ≥ 1 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `/` | 2,182 | 3 | 7 | 9 | 18 | 0 |
| `/demonstrations` | 139 | 9 | 15 | 16 | 18 | 0 |
| `/demonstration/*` | 1,642 | 4 | 9 | 11 | 17 | 0 |
| `/demonstration/*/children` | 184 | 4 | 8 | 12 | 15 | 0 |
| `/city/*` | 271 | 7 | 11 | 14 | 20 | 0 |
| `/city/*/calendar*` | 13,758 | 6 | 9 | 11 | 149 | 0 |
| `/city/*/tanaan` | 167 | 6 | 10 | 12 | 17 | 0 |
| `/tag/*` | 398 | 7 | 13 | 16 | 24 | 0 |
| `/organization/*` | 107 | 7 | 11 | 13 | 14 | 0 |
| `/calendar*` | 179 | 8 | 12 | 13 | 14 | 0 |
| `/set_language/*` | 1,375 | 5 | 6 | 7 | 111 | 0 |
| `/api/*` (main site) | 13,148 | 7 | 14 | 16 | 101 | 0 |
| `/static` | 35,936 | 2 | 4 | 5 | 105 | 0 |

11 December (to 13:20) looks the same: public families p99 6–20 ms. The public Go
API answered detail reads with p99 2–3 ms and list reads with p99 7–10 ms.

Desktop and mobile user agents are equally fast at the origin (desktop `/tag`
origin p50 11 ms).

The slowest requests in the window were administrator analytics pages (0.25–2.3 s,
full collection scans of the analytics collection, which also run every 15 minutes
in the background at 1–1.45 s each) and three static files at 0.5–0.9 s. That the
static files were slow clients rather than processing is a guess. None of these
touches public page reads.

## Edge against origin, from Finland

Interleaved probes from a client in Finland on 11 December, 13:43:15–13:44:02
(Europe/Helsinki): `/demonstrations`, anonymous and with a dummy cookie
alternating, one request a second, each a new TCP and TLS connection (no connection
reuse), Helsinki colo, all 200:

| Variant | n | TTFB p50 | p75 | p95 | max | after TLS p50 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| anonymous | 20 | 110 ms | 147 ms | 296 ms | 553 ms | 35 ms |
| dummy cookie | 20 | 119 ms | 181 ms | 301 ms | 394 ms | 38 ms |

At n = 20, each p95 and max rests on one or two requests. Connection setup was slow
in this run (TCP connect p50 about 20 ms): the run fell in a period when the
measuring machine was overloaded (about 13:30–14:05 Helsinki time), which inflates
client-side times. Interleaving keeps the comparison between the variants fair, but
the absolute values are not a clean baseline; a rerun follows below. The time after TLS is the part the site controls. An earlier sequential run
from the same client (13:24, n = 20 each, plus 40 requests to the edge-only
`/cdn-cgi/trace`) put the edge to origin and back leg at about 15 ms at p50. Raw
numbers: [experiments/20261211-ttfb-prod-probe-baseline.json](experiments/20261211-ttfb-prod-probe-baseline.json).

A rerun under the production testing protocol, after #1623, #1624 and #1627 were
deployed (11 December, 15:22–15:23 Helsinki time, 20 + 20 interleaved requests), put
the median time after TLS at 26.6 ms anonymous and 24.9 ms with the dummy cookie
(p95 46 and 40 ms). Cloudflare's own `Server-Timing` put the origin leg at a median of
6 ms. This rerun is provisional too: the measuring machine was still
overloaded, so a clean rerun on a dedicated lab host follows. The page server's own
`Server-Timing` breakdown does reach the client: Cloudflare adds its entries as separate
header lines, and the probe recorded only the last line, which is Cloudflare's. A check
request through Cloudflare carried both, and the Go API's breakdown reaches clients on the
API host. Raw numbers:
[experiments/20261211-ttfb-prod-probe-rerun.json](experiments/20261211-ttfb-prod-probe-rerun.json).

## Traffic and peaks

Typical daytime (08–22) load at the origin: about 1 request a second in total,
0.3 HTML pages a second and 0.2 API calls a second. Cloudflare saw about 202,000
requests in 24 hours against about 85,000 at the origin.

Peaks per day (10 December full day / 11 December to 13:20):

| Traffic | Max in 1 s | Max 10 s average | Max 60 s average |
| --- | ---: | ---: | ---: |
| HTML pages | 235/s (10 Dec, scanner 404s) / 25/s (11 Dec) | 58/s (10 Dec) / 13/s (11 Dec) | 10/s (10 Dec) / 8.9/s (11 Dec) |
| All requests, main site | 235/s (10 Dec) / 64/s (11 Dec) | 62/s (10 Dec) / 39/s (11 Dec) | 12/s (10 Dec) / 32/s (11 Dec) |
| `/api/*`, main site | 12/s (10 Dec) / 9/s (11 Dec) | 5.7/s (10 Dec) / 6.3/s (11 Dec) | 2.2/s (10 Dec) / 3.6/s (11 Dec) |
| Public API subdomain | 105/s (10 Dec) / 268/s (11 Dec) | 34/s (10 Dec) / 57/s (11 Dec) | 5.8/s (10 Dec) / 9.6/s (11 Dec) |

Every peak was a bot or scanner, and none slowed the origin (p99 6–39 ms during
the bursts). These are the peaks the origin absorbed in two days, not its limit.

## Redirects on the click path

Requests with a browser user agent (people and some scrapers):

| Redirect | 10 Dec | 11 Dec (to 13:20) |
| --- | ---: | ---: |
| `/set_language/*` 302 | 66 | 18 |
| `/demonstration/<occurrence>` 301 to its series | 60 | 26 |
| `/city/*/calendar*` 308 (missing slash) | 32 | 15 |

Bots made 4,449 calendar 308s on 11 December alone. The series 301 from listing and
home cards is removed by pull request #1624 (merged on 11 December, not yet deployed
at the time of writing).

## Caches

Redis hit rate 68.5% over two days, no evictions. Only anonymous `GET /` is cached
at the edge today, for 60 s: 1,016 hits, 1,163 misses and 561 expired answers
in 24 hours. Pull request #1633 proposes caching all anonymous public pages.

## Not measured

- The 28-day beacon percentiles without 13–24 November.
- The beacon tail without the crawler, per beacon (beacons carry no client identity).
- Change frequency of demonstrations (the Go change watcher does not log changes).
- Edge TTFB by colo: the Cloudflare plan in use does not expose edge timing fields.
- The API host's status mix. Only its 5xx answers to visitors were counted: up to
  about 140 a day on 14–22 November, 0–11 a day since 25 November.

## What follows from this

- Hypothesis: edge caching of anonymous HTML (pull request #1633) shortens page loads for visitors far from the origin. It needs the maintainer's
  approval, and its effect on real visitors is not measured yet.
- Excluding declared and fingerprinted crawlers from the desktop beacon figures (RUM
  lane) will show how much desktop tail is left.
- Which pages get a challenge when the security level is raised is a Cloudflare
  security setting and the maintainer's decision; it is not described here.
- The language switch and calendar redirects are the next redirect-first costs.
