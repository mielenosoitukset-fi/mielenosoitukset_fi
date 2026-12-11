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
TTFB and LCP keep using all samples.

The admin report and the export
show where definition 2 starts (`definition_markers`: the first date with a
`defs.v2` sample) and how much of each day came from each definition. The
script is served with `Cache-Control: no-cache` (checked 11 December 2026), so
browsers revalidate it on the next page load; only pages already open at the
deploy, and browsers without `crypto.getRandomValues`, send definition-1
beacons after it. Expect CLS and INP percentiles to rise after the marker:
that is the undercount disappearing, not a regression. TTFB and LCP are not
affected by the flushing change (both are final at the first hide).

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
The Mongo update requires the old bucket to still hold a sample, so an
inconsistent record cannot drive a bucket negative (`replacement_unmatched`).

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
  per beacon. Redis is already running on the production host (listening on
  127.0.0.1:6379, checked 11 December 2026) and the `redis` 7.2.1 client is
  already importable in the production virtual environment; it is now pinned
  in `requirements.txt` at that version.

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

### Export with the dashboard's permission

Chosen: `GET /admin/analytics/vitals/export.json` behind the existing
`VIEW_ANALYTICS` permission, at most 90 days per request. No new token
system (that would be an authentication change). The `vitals` list keeps the
stored document shape, and `boundaries` and `overflow_key` describe the
buckets. Readers must count the overflow key (`b123`, `b140`) as "above the
top bound": a percentile loop that stops at the last boundary and returns it
clips overflow silently. The report section of the export already handles
this; `scripts/perf/field_report.py` needs the same treatment and must use
`by.def.v2` for CLS and INP.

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
