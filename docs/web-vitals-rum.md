# First-party real-user Web Vitals

## Purpose

Synthetic checks remain useful for repeatable release comparisons, but they do
not represent the devices and networks visitors actually use. Public pages
therefore collect LCP, INP, CLS and TTFB through the official `web-vitals`
library and expose aggregate p50, p75, p95 and p99 values to administrators.

The implementation follows the upstream reporting lifecycle, including the
fact that INP has no sample when a visitor never interacts with the page:

- <https://github.com/GoogleChrome/web-vitals>
- <https://web.dev/articles/vitals>

## Browser payload and dependency

Since measurement definition 2 (December 2026) the browser sends one JSON
object per metric and page visit, and again whenever the value has changed by
a later hide:

```json
{"metric": "CLS", "value": 0.31, "nav": "navigate", "ect": "4g",
 "nonce": "<32 random hex digits>", "seq": 2}
```

- `nav` is the web-vitals navigation type (`navigate`, `reload`,
  `back-forward`, `back-forward-cache`, `prerender`, `restore`).
- `ect` is `navigator.connection.effectiveType` when the page loaded
  (Chromium only; empty elsewhere).
- `nonce` is 16 random bytes from `crypto.getRandomValues`, held only in the
  page's memory for one page visit (a bfcache restore starts a new visit). It
  is never stored in the browser and never reaches MongoDB.
- `seq` counts the beacons of that metric in the visit.
- A TTFB beacon also carries `parts` with the numeric `waiting`, `cache`,
  `dns`, `connection` and `request` durations. The page computes them from
  the navigation timing entry the standard web-vitals build reports with
  TTFB, using the attribution build's formulas (web-vitals 6.2.2,
  `src/attribution/onTTFB.ts`): times are measured from `activationStart`
  for a prerendered page, the waiting part ends at `workerStart` or
  `fetchStart`, and the request part runs from `connectEnd` to the TTFB
  value. Every part is clamped at zero. A bfcache restore has no navigation
  entry and sends no parts; its TTFB (always 0) is counted, not stored as a
  sample (see `quality.bfcache_restore`). Only the five numbers leave the page, never the
  entry, its URL or any other timing field.
- An LCP beacon carries `parts` with `ttfb`, `load_delay`, `load_duration`
  and `render_delay` (web-vitals 6.2.2, `src/attribution/onLCP.ts`): time to
  first byte, the wait until the LCP resource's request started, its load
  time, and the render delay after it arrived, each measured from
  `activationStart` and clamped at zero. Each is rounded to 0.1 ms, and they
  add up to the LCP value except when the resource entry found starts after
  the LCP value: its load duration is then clamped to zero and the sum is
  larger. The page finds the LCP element's resource timing entry by its URL,
  but sends only two classes: `lh`, where the resource came from (`self` the
  page's host, `cdn2` the image host, `other`, `inline` for data: and blob: URLs,
  `text` for an element without a resource), and `lc`, how it was fetched
  (`hit` no bytes transferred but a body, `revalidated` fewer bytes than the
  body, `network`, `opaque` a cross-origin resource without
  Timing-Allow-Origin, `missing` no resource entry, `none` no resource). A
  response from a service worker reports a `transferSize` of 0 and counts as
  `hit`. A bfcache restore, or a page without a valid navigation entry (its
  `responseStart` must be above zero and in the past, the library's own
  check), sends neither. The server stores a class value outside these lists
  as `unknown`.

It does not send the library's metric ID, the page URL, a DOM selector, a
user or session identifier, or any browser fingerprint. Without
`crypto.getRandomValues` the browser sends each metric once, as before.

`web-vitals` 6.2.2 is served from the versioned first-party path
`cdn2.mielenosoitukset.fi/vendor/web-vitals/6.2.2/`. The JavaScript SHA-256 is
`1e5e9b9af6b8d71cfef508e5a869c53b4cf2bbccad8c9b5ac664c34e93f6151a`.
The object is create-only and has a one-year immutable cache policy. The
application continues normally if this optional dependency or `sendBeacon`
is unavailable.

The public template also pins those exact bytes with Subresource Integrity and
loads the library only outside admin, account, board, and developer surfaces.
The browser therefore rejects a changed CDN response, and sensitive
application surfaces do not add this analytics executable to their existing
script trust boundary.

## Server validation and storage

`POST /api/analytics/vitals` returns a small successful response for accepted
and validation-rejected payloads so malformed analytics cannot break the page.
Requests over the endpoint or shared application rate limits receive HTTP 429
and are not recorded. A sample is stored only when:

- the metric is exactly CLS, INP, LCP or TTFB;
- the value is finite, non-negative and not above the sanity ceiling
  (600 000 ms, CLS 100);
- the request has a same-origin referrer that classifies as a public page; and
- the existing coarse user-agent classifier does not identify a bot.

The server derives `page_type` from the referrer and `device` from the existing
desktop/mobile/tablet/other classifier. It deliberately discards the resource
ID, so individual demonstration, organization, city or tag URLs never enter
the Web Vitals collection.

`web_vitals_daily` contains one document per local date, coarse page type,
coarse device type and metric. Each document stores only a count, sum, minimum,
maximum and fixed-bucket histogram, plus (since definition 2):

- `by.nav`, `by.ect`, `by.release` and `by.hour`: one marginal histogram per
  navigation type, connection type, deployed release (first 12 hex digits of
  the receiving Flask worker's `BUILD_SHA`) and Helsinki hour. Values outside
  the allowlists become `other`; missing ones `unknown`. They are marginals:
  the document can answer "TTFB of back/forward navigations on mobile tag
  pages", not cross-tabulations such as navigation type by release.
- `parts.<name>` on TTFB and LCP documents: fixed-bucket histograms of the
  sub-parts (5 ms to 60 s buckets plus overflow).
- `by.lh.<class>` and `by.lc.<class>` on LCP documents: the LCP histogram by
  element source and cache state, only for samples that carry LCP parts.
  Their total is the population with LCP parts; it starts at the release
  that added them. cdn2 has sent `Timing-Allow-Origin` since 11 December 2026
  12:39:15 UTC. Copies of cdn2 images that browsers cached before then lack
  the header and show as `opaque` until they expire; for those the request
  start is unknown and the split between load delay and load duration uses
  the resource's start time instead (as the library does).
- `defs.v1` / `defs.v2`: samples per measurement definition, and `by.def`:
  the histogram of each definition's samples, so reports can use only
  definition-2 CLS and INP values.
- `quality.*`: data-quality counters (overflow, over_ceiling, replaced,
  replacement_stale, replacement_orphaned, replacement_unmatched,
  dedupe_unavailable).
- `quality.bfcache_restore` on TTFB documents: bfcache restores. web-vitals
  reports a restore's TTFB as 0, so restores are counted here and kept out of
  `count`, `sum`, the histogram and every marginal: TTFB figures describe
  page loads that reached the network or the HTTP cache. For a CrUX-style
  TTFB that includes restores, add this many 0 ms samples.
- `release_seen.<release>`: when the release first reported a sample, used
  as the deployment annotation.

Bucket keys and every field-path segment come from closed server-side sets,
keeping document shape and database cardinality bounded even if the public
endpoint receives unusual input. The unique index and the number of documents
are unchanged. A TTL index removes daily documents after 400 days.

### Final values and replacement

The browser flushes on every `visibilitychange: hidden` and on `pagehide`,
sending only metrics whose value changed since the previous flush. The first
beacon of a metric adds a sample. A later beacon from the same visit
(`nonce`, higher `seq`) replaces it: the server moves the sample from its old
bucket to the new one in the document where it was first counted (including
the day before, after midnight) and adjusts `sum`; `count` is unchanged.
Stale, duplicate and orphaned beacons are dropped and counted.

The server remembers the visit's current bucket in Redis for six hours after
its latest beacon, under a key derived by SHA-256 from the nonce and metric.
If Redis is unavailable the server counts first values once, as definition 1
(`defs.v1`), and counts the fallback in `quality.dedupe_unavailable`; above
10 000 new records an hour it does the same and counts `quality.dedupe_full`.
A failed write or an unmatched replacement releases the visit's Redis record,
so its later beacons are counted as orphaned rather than applied to another
visit's sample. Only CLS and INP use Redis; LCP and TTFB are final when first
sent. A beacon with a nonce and an invalid sequence is rejected and counted in
`quality.bad_sequence`. The client never tells the server what to decrement. See
`docs/performance/velocity/rum-integrity.md` for the alternatives and why
this one was chosen.

### Overflow

Values above the top bucket (60 000 ms, CLS 5.0) are kept in an explicit
overflow bucket (`b123` for millisecond metrics, `b140` for CLS) and counted
in `quality.overflow`. A percentile that lands there is reported as an
overflow (`> 60 000 ms`), never as a clipped number, in the field report and
in the admin dashboard and explorer alike. Only values above the sanity
ceiling are rejected, and those are counted in `quality.over_ceiling`. Before
definition 2 values above 60 000 ms were rejected, so a TTFB or LCP window
that spans the first definition-2 day is flagged
(`crosses_definition_marker`).

### Automated browsers (field population 2)

Since December 2026 a sample is kept out of the histograms when the browser
announces automation:

- `navigator.webdriver` is set (client code `wd`);
- the browser's own client hints name a HeadlessChrome brand (`hb`);
- the `Sec-CH-UA` request header names one (`hh`, checked by the server);
- the user agent carries a VELOCITY lab marker: `moso-velocity-lab`,
  `VelocityLab` or `velocity-critpath` (`lu`, checked by the server).

User agents that name themselves a bot, crawler, spider or headless browser
were already dropped by the device classification before any counter, and
still are. The server stores only the codes' counters, never the user agent
or the `Sec-CH-UA` value.

The page computes the codes once per page load and sends only the codes in
`auto`, never the user agent or the hints themselves. Two weaker signals are
counted but never exclude a sample, because real browsers trip them too
(user-agent switchers, Android Chrome's "Desktop site" mode, which sends a
Linux desktop user agent while the hints say Android, and older in-app
WebViews without client hints): `nd` (the user agent claims Chrome 90 or later but the browser
has no client hints, or hints without brands) and `pm` (the user agent names a
different platform than the client hints; "Chromium OS" counts as
"Chrome OS"). A plain user-agent string never decides on its own: the
crawler found in December 2026 sends the same string as real Linux desktops.

Counters, per page family, device and metric, only on a visit's first beacon
of the metric:

- `quality.automated`: samples kept out (or, in observe-only mode, recorded)
  because of a strong signal;
- `quality.automation_<code>`: each signal, weak ones included, so their reach
  can be compared with the volume found in the logs.

The check runs before the replacement claim, so an excluded visit never holds
a dedupe key. Every new sample of the filtered population adds `pop.v2`; the
report and export derive a dated `population_markers` entry from the first day
it appears. Older documents are not rewritten.

`WEB_VITALS_EXCLUDE_AUTOMATED: false` in `config.yaml` (a quoted `"false"`,
`"0"`, `"no"` or `"off"` too) switches to observe-only mode: the counters keep
running, samples are recorded as before and add `pop.v1` instead of `pop.v2`,
and the export's `population` is 1. An excluded visit is counted as
`automated` even when its value is above the sanity ceiling. Pageviews are
not filtered, so samples per pageview on families that crawlers visit drop
after the change; that drop is not survivorship loss.

The field report flags every row whose window starts before the first
population-2 day (`crosses_population_marker`): percentiles there mix samples
with and without automated browsers, so a change across the marker is not a
speed change.

## Percentiles and interpretation

The admin analytics page combines the selected date range and shows percentiles
only after at least ten samples exist for a metric. Percentiles are nearest-rank
upper bounds from fixed histogram buckets, not falsely precise raw-event
calculations. Millisecond metrics use 50 ms buckets through 5 seconds and
250 ms buckets through 10 seconds; CLS uses 0.01 buckets through 1.0.

Use p75 for the standard Core Web Vitals health view and p95/p99 to find tail
problems. Always read the sample count. INP normally has fewer samples because
non-interactive visits do not produce an INP value, and browser support can
also make metric sample sizes differ.

## Field report and export

`mielenosoitukset_fi/utils/web_vitals_report.py` builds the VELOCITY field
report: p50, p75, p90, p95 and p99 per window (rolling 24 h from the hour
marginals, 7 d and 28 d), always separately for mobile, desktop and tablet,
each with its sample count, a 95% distribution-free confidence interval from
order statistics (mapped to bucket edges), the mission's minimum-sample flag
(p50/p75 100, p90/p95 400, p99 2000), good/needs-improvement/poor shares and
the overflow count. CLS and INP percentiles use only definition-2 samples
(`excluded_samples` counts the older ones). The data-quality section compares TTFB samples with
pageviews per page family and device, CLS and INP coverage relative to TTFB,
and sums the quality counters.

`GET /admin/analytics/vitals/export.json?days=28` (at most 90 days) returns the same report,
the raw daily aggregates (`vitals`, in the stored shape), daily pageview
counters, bucket boundaries, the overflow keys, deployment annotations and
definition markers. It needs a global `VIEW_ANALYTICS` grant and is sent
with `Cache-Control: no-store`.

## Operational checks

After deployment:

1. Confirm `/health` reports the deployed commit.
2. Load one public page and confirm the first-party Web Vitals asset succeeds.
3. Interact with the page, hide it, and confirm only allowlisted metric, value,
   navigation, connection, nonce, sequence and TTFB sub-part payloads reach
   the endpoint, and that a CLS growth after returning to the tab is sent
   with the same nonce and a higher `seq`.
4. Confirm aggregate documents contain no raw route, resource ID or identifier.
5. After ten or more samples, confirm the admin p50/p75/p95/p99 table renders.
6. Treat a missing optional metric as an observability warning, not a public
   availability incident; use emergency alerting only if the production site
   itself is materially affected.

## Dashboard page filter

The Core Web Vitals section at `/admin/analytics/` accepts `vitals_page` from
the existing closed `PAGE_TYPE_LABELS` set (for example `index`,
`demonstrations` or `demonstration`). Missing/unknown values show all pages.
Only Web Vitals are scoped; the other dashboard reports retain their normal
range. Page and range selections survive each other. The query filters the
existing daily histograms by `page_type`, without new collection, tracking,
identifiers or raw paths. Samples from individual content URLs remain grouped
by page family. Counts and the ten-sample threshold apply independently to
each metric in the selected scope. Histogram bucket upper bounds and
LCP/INP/CLS/TTFB units retain their existing meaning.

## Page performance explorer

The performance section starts with the whole site's daily average for the
selected 7/14/30/90-day window. The table lists all existing page families,
showing their normalized URI pattern, period average, histogram p50/p95/p99 and
sample count for TTFB (default), LCP, INP or CLS. Selecting a row changes the
chart immediately; native GET links preserve keyboard/no-JavaScript navigation
and shareable `vitals_page`, `vitals_metric` and `range` parameters. The whole-site
row/button resets the selection. Metric and date controls preserve the page.

A single projected read of the existing daily histograms supplies the selected
metric's table and chart data. Every mean is `sum / count`, including the
site-wide series across page/device buckets; daily means are never averaged
together. Days with fewer than ten samples are gaps, not zero-duration results.
Period statistics use the same ten-sample threshold. Percentiles retain the
fixed-bucket upper-bound interpretation. CLS is unitless; other metrics use ms.
The chart uses straight segments and does not connect missing days.

URI labels reflect the already stored coarse `page_type` groups. Content IDs
share one row; historical campaign/calendar/general page groups cannot be split
into more specific endpoints retroactively. This change does not collect raw
URLs, introduce tracking identifiers or add a database collection/index. Other
analytics reports keep their existing scope, and access permissions are unchanged.
