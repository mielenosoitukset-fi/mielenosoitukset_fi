# VELOCITY: real-user monitoring integrity

Every VELOCITY field claim is judged on `web_vitals_daily`. This file records
what was wrong with that data, what changed in measurement definition 2, the
decisions behind it with the alternatives considered, and how to read the
numbers. User-facing details of the pipeline are in
[docs/web-vitals-rum.md](../../web-vitals-rum.md).

## Measurement definition 2 (December 2026)

| Area | Definition 1 (until the deploy of definition 2) | Definition 2 |
| --- | --- | --- |
| CLS, INP value | Value at the first `visibilitychange: hidden` (or `pagehide`); later growth in the same visit never sent | Final value of the visit: every hide sends a changed value; the server replaces the visit's earlier sample |
| Sample count | One per metric per visit | One per metric per visit (unchanged) |
| Values above the top bucket | Rejected silently (> 60 000 ms, CLS > 5.0) | Counted in an explicit overflow bucket; only values above a sanity ceiling (600 000 ms, CLS 100) are rejected, and those are counted |
| Dimensions | date, page family, device | Same document key, plus marginal histograms for navigation type, effective connection type, release and Helsinki hour, and TTFB sub-part histograms |
| Data-quality counters | None | `quality.*` and `defs.v1`/`defs.v2` per document |

Historical documents are kept as they are. Every sample is also counted in a
per-definition marginal (`by.def.v1`, `by.def.v2`), and the field report
computes CLS and INP percentiles from `by.def.v2` only, reporting how many
older samples it left out (`excluded_samples`). In the rolling 24-hour window
hour and definition are not cross-tabulated, so it flags
`mixed_definitions` instead. A CLS or INP claim therefore needs the mission's
minimum samples of definition-2 data, which takes days after the deploy.
TTFB and LCP keep using all samples. The admin dashboard and explorer follow
the same rule: CLS and INP from definition-2 samples only, with the number of
older samples left out shown, and no CLS/INP mean where samples were left
out (the stored sum covers all of them).

The admin report and the export
show where definition 2 starts (`definition_markers`: the first date with a
`defs.v2` sample) and how much of each day came from each definition. The
script is served with `Cache-Control: no-cache` (checked 11 December 2026), so
browsers revalidate it on the next page load; only pages already open at the
deploy, and browsers without `crypto.getRandomValues`, send definition-1
beacons after it. Expect CLS and INP percentiles to rise after the marker:
that is the undercount disappearing, not a regression. TTFB and LCP are not
affected by the flushing change (both are final at the first hide), but
their tail is: before the deploy, values above 60 000 ms were rejected; now
values up to 600 000 ms are kept in the overflow bucket. A TTFB or LCP
window that spans the first definition-2 day blends the two, so the field
report flags it (`crosses_definition_marker`). Compare TTFB and LCP across
the marker below the 60 000 ms bound only (p99 and lower are unaffected
unless more than 1 % of samples overflow).

Do not compare CLS or INP values computed from definition-1 data (the
baseline in `baseline.json`) with definition-2 values, and do not claim a
CLS/INP improvement across the marker.

## Decisions

### Final values: nonce + sequence replacement in Redis

Chosen: each beacon carries a random per-visit nonce (16 bytes from
`crypto.getRandomValues`, memory only) and a per-metric sequence number. The
server keeps `hash(nonce, metric) → {seq, bucket, value, first dimensions}` in
Redis for six hours after the latest beacon (sliding), atomically via one Lua
script. A higher `seq` moves the sample between buckets in the document where
it was first counted; `count` is unchanged. Lower or equal `seq` (out of order,
duplicate) and replacements without a stored record (expired, first beacon
lost) are dropped and counted (`replacement_stale`, `replacement_orphaned`).
Redis and MongoDB are updated in two steps, so they can disagree: a MongoDB
write fails after the claim, a claim times out after the script already ran,
or two replacements reach MongoDB in reverse order. Three rules keep one
visit from moving another visit's sample:

- The MongoDB replacement requires every decremented key (the histogram
  bucket, each marginal bucket and the overflow counter) to still hold at
  least one. Otherwise nothing changes and it is counted
  (`replacement_unmatched`).
- On a failed write, an unmatched replacement or a claim error, the server
  releases the claim: a second Lua script deletes the Redis record only while
  it still holds the claimed `seq`. The visit's later beacons are then
  counted as orphaned instead of being applied to the wrong bucket.
- Readers no longer hide a negative cell behind a clamp: the data-quality
  report counts them (`negative_buckets`, derived when read).

Only CLS and INP use Redis. LCP is final at the first hide and TTFB is
reported once, so their beacons are counted directly; a second beacon for
them is counted as `replacement_unexpected`. Redis holds at most 10 000 new
records per UTC hour (about 300 bytes each, six-hour expiry), so a flood of
nonces cannot grow it without bound; above the cap the first value is
counted once as definition 1 (`dedupe_full`). Samples counted without a
record, because Redis was unavailable or full, are definition 1 (`defs.v1`,
`by.def.v1`): only their first value is known. A beacon with a nonce but an
invalid sequence (0, above 1000, not an integer) is rejected and counted
(`bad_sequence`) instead of being added as a second sample.

Alternatives rejected:

- *Flush only on `pagehide` plus a final hidden.* Mobile Safari often never
  fires `pagehide` when a backgrounded tab is discarded, and a page cannot know
  which hide is its last. This loses mobile data more than desktop data and
  would bias exactly the mobile/desktop comparison VELOCITY depends on.
- *Stateless "accept latest": the client sends its previous value and the
  server decrements that bucket.* The client would decide what to remove from
  the aggregate, and out-of-order or cross-midnight beacons cannot be detected.
- *A MongoDB collection with a TTL index for the dedupe state.* Works, but is
  a new collection and index (maintainer approval) and adds a durable write
  per beacon. Redis already runs beside the application in production, and
  the `redis` client it uses is now pinned in `requirements.txt` at the same
  version (7.2.1).

Failure mode: if Redis is unreachable the server counts each metric's first
value once (definition-1 semantics), retries Redis after 60 seconds, and
counts every affected beacon in `quality.dedupe_unavailable`, so a Redis
outage shows up as a data-quality problem rather than silently changing the
numbers.

Privacy: the nonce identifies one page visit for at most six hours after its
latest beacon, is never stored in the browser and never reaches MongoDB. The
Redis key is a SHA-256 of nonce and metric; the record holds only the
aggregate dimensions the histogram already uses.

### New dimensions as marginals inside the existing daily document

Chosen: `by.nav.<type>`, `by.ect.<type>`, `by.release.<sha12>`,
`by.hour.<HH>` and `parts.<name>` are histograms nested in the existing
`(date, page_type, device, metric)` document. The unique index, document count
and TTL stay unchanged; no migration is needed.

Rejected: adding the dimensions to the document key. A full cross-product
(6 navigation × 6 connection × releases × hours) would multiply the roughly
240 documents a day and require a new unique index (schema change). The cost
of marginals: no cross-tabulation between the new dimensions (for example
navigation type by release). Each marginal is still split by page family and
device.

Every field-path segment comes from a server allowlist (`other` / `unknown`
otherwise); the release must match 12 lowercase hex digits. This rules out
MongoDB field-path injection from the public endpoint.

### Release from the server, not the page

Chosen: the first 12 hex digits of the receiving Flask worker's `BUILD_SHA`.
Flask, the Go API and the React host deploy together from one commit
(`docs/production-deployment.md`), so this identifies the release without
trusting a client-supplied string. Limitation: a tab opened before a deploy
and hidden after it is attributed to the new release. The first time each
release reports a sample (`release_seen`) is the deployment annotation.

### TTFB sub-parts from the navigation entry, not the attribution build

Chosen (option B, approved by the VELOCITY lead on 11 December 2026): the
page computes the five TTFB parts itself from the navigation timing entry
that the standard web-vitals build already passes with TTFB, using the
attribution build's formulas. Loading the attribution build instead would
need a new file on cdn2 and a change to the page head, which belongs to the
critical-path lane.

- **Same formulas as the library.** Times relative to `activationStart`, each
  clamped at zero; waiting ends at `workerStart || fetchStart`; request runs
  from `connectEnd` to the TTFB value. Tests pin the result for fixture
  entries (normal, service worker, prerender during and after the response,
  inconsistent timings).
- **One difference.** The library can return a negative part when a browser
  reports timings out of order; the page clamps every part at zero, so the
  parts can then add up to more than the TTFB value (the library's always
  add up to it exactly).
- **bfcache restores** report TTFB 0 with no navigation entry of their own and
  send no parts. Before this change that value was lost: web-vitals
  reports it from a capture-phase `pageshow` listener, which ran before the
  page's own non-capture listener started the new visit, so the value went
  into the discarded previous visit. The page's listener is now a capture
  listener registered before the web-vitals callbacks.
- **Restores are counted, not stored as TTFB samples** (asked by the
  VELOCITY lead on 11 December 2026: telemetry must not look like a speed
  gain). Stored as samples, every restore would add a TTFB of 0 (the
  library's definition, also used by CrUX), and the TTFB percentiles would
  drop at the release without any page getting faster. Removing them when
  reading is not exact: the hour marginals behind the rolling 24-hour window
  are not split by navigation type. So the server counts a restore's TTFB in
  `quality.bfcache_restore` on the TTFB document and adds nothing to
  `count`, `sum`, the histogram or any marginal. TTFB therefore has no break
  at the release, `ttfb_per_pageview` keeps meaning page loads (a restore
  never reaches the server as a pageview), and no population marker is
  needed. For a CrUX-style TTFB, add the counted restores as 0 ms samples.
  LCP, CLS and INP restore samples were already recorded before this change
  and keep their meaning.

### Rolling 24 hours from hour marginals

Chosen: `by.hour.<HH>` lets the report build a true rolling 24-hour window
from today's and yesterday's documents. Documents written before definition 2
have no hour marginal; the 24-hour window then reports `complete: false`.
The 24-hour window has no mean, because hour marginals carry counts only.

### Overflow and sanity ceiling

Chosen: an explicit overflow bucket (`b123` for milliseconds, `b140` for CLS)
and a separate sanity ceiling for rejection (600 000 ms; CLS 100), with
counters for both. A percentile in the overflow bucket is reported as
`overflow: true` with the top bound as a floor.

### Uncertainty: order-statistic interval, not bootstrap

Chosen: the distribution-free 95% interval for a quantile from order
statistics, ranks `n·p ∓ 1.96·√(n·p·(1−p))`, mapped to the lower edge of the
bucket holding the lower rank and the upper edge of the bucket holding the
upper rank. It is deterministic, needs no random resampling and costs one pass
over the histogram. A bucketed bootstrap gives a similar answer for these
sample sizes but costs hundreds of resamples per cell on an admin request.

Each percentile also carries the mission's minimum-sample flag (p50/p75 100,
p95 400, p99 2000; p90 is not a target and uses the p95 minimum).

### Export with a global analytics grant

Chosen: `GET /admin/analytics/vitals/export.json` behind a global
`VIEW_ANALYTICS` grant (`global_permission_required`), at most 90 days per
request, because the export covers the whole site. No new token system (that would be an
authentication change). Daily documents with fewer than five samples
(`small_cell: true`) leave out `min`, `max`, `parts`, `release_seen` and the
hour and release marginals, which could single out one visit. The `vitals` list keeps the
stored document shape, and `boundaries` and `overflow_key` describe the
buckets. Readers must count the overflow key (`b123`, `b140`) as "above the
top bound": a percentile loop that stops at the last boundary and returns it
clips overflow silently. The report section of the export already handles
this; `scripts/perf/field_report.py` needs the same treatment and must use
`by.def.v2` for CLS and INP.

### Automated browsers: exclude on strong signals, count everything

Chosen: field population 2 keeps samples out when the browser announces
automation (`navigator.webdriver`, a HeadlessChrome client-hint brand, or the
same brand in `Sec-CH-UA`) or the user agent carries our own lab marker
(`moso-velocity-lab`, `VelocityLab`, `velocity-critpath`), and counts each
signal per page family and device. User agents that name themselves a bot,
crawler, spider or headless browser (`HeadlessChrome/…`, `ShapBot/0.1.0`)
were already dropped before any counter by the device classification; that
is unchanged, so such beacons never reached the histograms and are not
counted either.
On 11 December 2026 the VELOCITY lead decided, under the maintainer's rules,
to filter in RUM only and to block nothing: robots.txt and Cloudflare stay
unchanged.

- **Not a user-agent rule.** The crawler behind the desktop anomaly sends
  `Chrome/145.0.0.0` on `X11; Linux x86_64`, which real Linux users share.
- **Weak signals are counted only.** User-agent and client-hint mismatches also
  come from real people: user-agent switchers, Android Chrome's "Desktop
  site" mode (Linux user agent, Android hints) and older in-app WebViews.
- **Unverified reach.** The crawler already strips "Headless" from its user
  agent and may hide the other signals as well. Beacon bodies and client
  hints are not logged, so this cannot be checked before release. Success
  check after release: for the same window, compare `quality.automated` on
  the TTFB documents (one beacon per visit) of tag and organization desktop
  with the crawler share of the same pages' requests in the access logs, and
  mark Cloudflare challenge periods, which keep most crawlers out of both. If
  the automated share stays near zero while the logs still
  show the crawler, the filter does not reach it and the anomaly stays open.
  Read `automation_nd` on the same documents too: a crawler that overrides
  its user agent through automation tools usually leaves empty brands and
  trips only `nd`, and that count decides whether `nd` should become strong.
- **No before/after claim across the population marker.** The field report
  flags windows that start before the first population-2 day
  (`crosses_population_marker`): desktop percentiles on crawled families will
  move when crawler samples leave, which is not a speed gain.
- **Known limits of the counters.** Only a visit's first beacon of a metric
  is counted, so a visit whose first beacon was lost is not counted, and a
  first beacon delivered twice is counted twice (rare: `sendBeacon` does not
  retry). `nd` now also fires when client hints exist but carry no brands.
- **No definition bump.** CLS/INP readers select `by.def.v2`; bumping the
  measurement definition would silently drop new samples from them. The
  population has its own counter (`pop.v2`; `pop.v1` in observe-only mode)
  and dated marker; the export names the population new samples join.
- **Revert.** `WEB_VITALS_EXCLUDE_AUTOMATED: false` in `config.yaml`
  (observe-only, counters keep running; a quoted `"false"` works too), or
  `git revert -m 1 <merge commit of the pull request>` on `main`.

### LCP sub-parts computed in the page, classes instead of URLs

Chosen: the page computes the four LCP sub-parts with the attribution
build's formulas from the standard build's LCP entry, the navigation entry
and the LCP resource's timing entry, as for TTFB, so no second library is
loaded. The resource is classified, never named: `lh` (host class) and `lc`
(cache state) are bounded enums stored as LCP marginals. The cache state
uses the transferred bytes: none with a body is a cache hit, fewer than the
body a revalidation (a 304 carries headers only). A rule based on
`encodedBodySize < decodedBodySize` was considered and rejected: it means
the body was compressed, and says nothing about a cache. Images, most LCP
resources, are rarely compressed, so the rule would miss almost every cache
hit, and it would mark a compressed SVG fetched over the network as cached.
Cross-origin resources without `Timing-Allow-Origin` hide their sizes and
request start (`opaque`); cdn2 sends the header since 11 December 2026 12:39:15 UTC, but
browser-cached copies from before then stay `opaque` until they expire, so
expect the cdn2 `opaque` share to fall over the first weeks; compare cdn2
cache states only once it has.

Limits: the resource timing buffer holds 250 entries by default; on a page
that fills it the LCP resource is `missing` and its load delay and duration
count as render delay. The attribution build keeps its own buffer and would
find it; the `missing` share shows whether that matters.

## Coverage and known blind spots

- CLS has no samples from Safari (no Layout Instability API), so CLS is a
  Chromium-and-Firefox metric. `ect` exists only in Chromium. Read
  `cls_per_ttfb` and the `ect` marginal with that in mind.
- INP exists only for visits with an interaction.
- Abandoned loads before the deferred web-vitals library runs never report
  (survivorship bias). The data-quality section compares TTFB samples with
  pageviews per page family and device; see the measured coverage below.
- Pages served from the Cloudflare cache never reach Flask, so on cached routes
  the pageview denominator undercounts and the ratio can exceed 1. React-hosted
  listing routes count pageviews with a JavaScript beacon, which is gated on
  JavaScript like the vitals themselves.

## Data notes by date

Days whose field data is known to be distorted. Exclude them from baselines
and before/after claims for the segments named.

### 11 December 2026: desktop beacons from the maintainer's address

The production web server's access log (read-only, aggregate counts, through
15:08 EET) shows 49 `POST /api/analytics/vitals` requests from the
maintainer's own address that day:

- 6 with a VELOCITY lab user-agent marker (13:19 EET), lab runs that did not
  yet block beacons;
- 3 with a headless user agent (13:51 EET), dropped by the device
  classification and never counted;
- 40 with an ordinary desktop browser user agent (00:33 to 14:16 EET), on the
  front page, the demonstration list and detail pages and a city page. These
  cannot be told apart from the maintainer's own browsing; the lab ledger
  (`prod-test-windows.jsonl`) starts at 14:35 EET, after all of them.

Of the 202 desktop beacons with a non-bot user agent that day, 46 (23 %)
came from this address; mobile has none. **Treat 11 December desktop data as
distorted**; mobile and tablet are unaffected. 10 December has 2 such
beacons (23:37 EET), which is not material. Since the production testing
protocol of 11 December, lab runs block beacons and mark their user agent,
and field population 2 (pull request #1651) keeps lab user agents out.

The same logs show `ShapBot/0.1.0` sending 1 618 beacons on 11 December
(5 on 10 December) with its own user agent. The device classification drops
every user agent containing "bot", so none of them reached the histograms.

## Field investigations

### Desktop slower than mobile on /tag, /organization and /calendar

Checked on 11 December 2026 with read-only Apache logs (27 Nov – 10 Dec) and
MongoDB aggregates. Only counts were printed; no addresses, identifiers or full
URLs were kept.

**Verdict: the slow desktop medians on these three page families come from one
automated crawler, not from real desktop visitors.** It is the rendering stage
of the ExaSearchBot crawler. It uses an ordinary desktop Chrome user agent
(`Chrome/145.0.0.0` on `X11; Linux x86_64`) with no "bot" or "headless" in it,
so Flask files it as desktop.

- It sends 93 % of desktop vitals visits on tag pages, 81 % on organization
  pages and 67 % on the calendar, and nothing in the mobile bucket.
- 1,463 of its 1,464 beacons follow an `ExaSearchBot/1.0` fetch of the same
  page from the same network 4–7 seconds earlier. Its traffic comes from one
  network block, runs around the clock and never interacts with the page
  (INP per TTFB sample 0.07 on tag desktop, against about 0.5 for people).
- It is not ours: none of it comes from the operator, home or CI addresses.
- On days when the crawler is light, desktop TTFB p50 on these families is
  250 ms and LCP p50 1,000 ms, close to mobile (100 ms and 850 ms).
- Signed-in users (about 0 % of these beacons) and Cloudflare caching (the
  HTML is `no-store` and `DYNAMIC`, origin p50 about 10 ms on every device) are
  ruled out.

Until the crawler is kept out, read desktop medians on tag, organization and
calendar pages as crawler numbers. Keeping it out (robots.txt, a Cloudflare
rule, or a filter in analytics) changes crawler policy or the measured
population, so it is the maintainer's decision.

### Coverage: vitals samples per pageview

TTFB samples per server-counted pageview, 14 days (27 Nov – 10 Dec):

| Page family | Desktop | Mobile |
|---|---|---|
| Front page | 0.86 | 0.85 |
| Demonstration list | 1.07 | 1.00 |
| City | 1.10 | 1.40 |
| Tag | 0.36 | 1.07 |
| Organization | 0.52 | 0.98 |
| Calendar | no pageviews | no pageviews |

- Ratios near 1 mean little survivorship loss on those families. Ratios above
  1 come from pageviews that are not counted (city calendars, `DNT`), not from
  extra samples.
- Tag and organization desktop are low because of the crawler above.
- The calendar has recorded no pageviews since 4 November:
  `_public_app_listing_path` does not accept `/calendar`, `/city/<x>/calendar`
  or the React information pages, so their beacons are dropped. This is a
  separate bug.
- Demonstration detail views are stored in the older `analytics` collection
  without a device, so their ratio cannot be computed per device.
- Apache shows the page HTML fetched far more often than the JavaScript
  pageview beacon is sent (tag desktop: 869 page loads, 274 beacons), so both
  pageviews and vitals miss clients that never run JavaScript.
