# LCP tail on the demonstration listing (VELOCITY lane lcp-tail)

Question: why do real mobile visitors of `/demonstrations` report LCP in the
15-30 s bucket at p99, the home page in the 10-15 s bucket, and how do we remove
that tail? Investigated 2026-12-11. All times in this file are milliseconds
unless stated; dates are Helsinki dates.

## Verdict

- **The tail is real slow loading, not a measurement artefact.** On slow mobile
  links the first card's picture, which is the listing's LCP element, is found
  late (it is `loading="lazy"`, so the browser waits for the stylesheets and the
  first layout) and then shares a thin link with about half a megabyte of other
  downloads: the app bundle, three Font Awesome webfonts, stylesheets, Google
  Fonts and the next card's picture. When the first card is an unresized
  upload (up to 1.8 MB), the picture itself is the slow download.
- **H1 (scroll keeps LCP running) is rejected** for Chromium and WebKit, by
  source reading and by lab runs. No RUM change is needed for it.
- **H2 (background, prerender, bfcache, in-app preloading)** is handled by
  web-vitals in Chromium; Safari's background-tab case is possible but
  unquantified and cannot produce the listing-specific shape on its own.
- **H4 (TTFB tail)** adds up to about 3 s at p99 and is part of every slow
  load, but cannot produce 15-60 s alone.
- **Fix shipped in this lane:** on the listing and Today pages, the first card
  of the topmost batch loads its picture with
  `loading="eager" fetchpriority="high"` (lab, PROVISIONAL: −808 ms mobile,
  −2156 ms at 400k, −5952 ms at 128k; −16 ms VALID on desktop). The Pride and
  organization pages keep it lazy: their list starts below a map or a
  profile. Card-size picture copies are prepared here for the
  maintainer's decision; the other fixes belong to other lanes. All are listed
  under "Remaining work".
- **H5 (edge challenges on `/`)** is not the cause of the 28-day tail.

## Field evidence

Source: `web_vitals_daily` export of 2026-12-11 13:10 Helsinki time (the export behind
`baseline.json`), window 2026-11-14..2026-12-11, LCP samples per histogram
range:

| Page type | Device | n | 5-10 s | 10-15 s | 15-30 s | 30-60 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| demonstrations | mobile | 1709 | 26 | 10 | 14 | 13 |
| demonstrations | desktop | 514 | 10 | 1 | 1 | 0 |
| index | mobile | 2342 | 45 | 15 | 10 | 1 |
| city | mobile | 2983 | 46 | 6 | 7 | 1 |
| demonstration | mobile | 2358 | 52 | 12 | 3 | 2 |
| organization | desktop | 102 | 12 | 2 | 0 | 1 |

- The listing's mobile tail does not decay: per second of bucket width it is
  2.0 (10-15 s), 0.9 (15-30 s) and 0.4 (30-60 s) samples, and the largest
  daily maxima are 59.9 s and 59.7 s. Values above 60 s are rejected at ingest
  under measurement definition 1, so the distribution is censored, not flat:
  the real tail continues past 60 s. PR #1631 adds an overflow bucket.
- The p99 claims are below the mission's 2000-sample minimum; the tail is
  still at least 1.6 % of listing mobile samples above 15 s (27 of 1709).
- Tail samples are spread over many days (1-7 per day above 10 s), not one
  incident.
- `organization/desktop` p99 is one sample above 15 s out of 102: too few to
  analyse.
- Mobile LCP n is 88 % of mobile TTFB n while CLS n is 49 %. WebKit has no
  Layout Instability API, and Playwright's WebKit 26.6 build does expose
  `largest-contentful-paint`, so the ratio implies that iOS Safari reports LCP
  and supplies roughly four in ten mobile LCP samples.

Browser mix of Web Vitals beacons by referring page (origin access log, 14
days to 2026-12-11, counts only; mobile classes):

| Page | Android Chrome | iOS Safari | Facebook in-app | other mobile | Facebook share of mobile |
| --- | ---: | ---: | ---: | ---: | ---: |
| `/demonstrations` | 1981 | 684 | 163 | 462 | 5.0 % |
| `/` | 2024 | 1056 | 302 | 710 | 7.4 % |
| `/demonstration/*` | 2286 | 1180 | 60 | 652 | 1.4 % |
| `/city/*` | 4025 | 1888 | 3 | 1056 | 0.04 % |

## H1: measurement artefact from scrolling or auto-loaded cards. Rejected

- web-vitals 6.2.2 `onLCP` (byte-identical to the pinned
  `cdn2` file, SHA-256 `1e5e9b9a…151a`) finalizes only on `keydown`, `click`
  and `visibilitychange`, and relies on the browser to stop emitting entries
  after a scroll. `site_analytics.js` keeps the last value until the page is
  hidden.
- WebKit (`Source/WebCore/page/LargestContentfulPaintData.cpp`, every
  revision since the first LCP commit `56565b0ae7`, September 2025) drops a
  candidate when `wasEverScrolledExplicitlyByUser()` or
  `hasDispatchedInputEvent()` is true. On iOS a finger scroll arrives from the
  UI process through `WebPage::updateVisibleContentRects` →
  `applyScrollUpdate(…, ScrollType::User)` → `scheduleScrollEvent()` →
  `setLastUserScrollType(Explicit)`, so a touch scroll sets the flag.
  Programmatic scrolls do not.
- Lab (`scripts/perf/lcp_tail/stop_semantics.mjs`; Playwright 1.63 with
  Chromium 153 and WebKit 26.6; synthetic page, 390×844 viewport). "Appended":
  a larger image added 0.5 s after the input. "Pending": a larger image already
  laid out in the first viewport whose response arrives 3 s after load start,
  with the input at 1 s. Each scenario ran three times; the final LCP
  element was the same in all three runs of every combination.

  | Input | Appended, Chromium | Appended, WebKit | Pending, Chromium | Pending, WebKit |
  | --- | --- | --- | --- | --- |
  | none | reported | reported | reported (3016) | reported (3036) |
  | mouse wheel scroll | not reported | not reported | not reported | not reported |
  | `scrollTo()` (programmatic) | reported | reported | not run | not run |
  | click | not reported | not reported | not reported | not reported |
  | keydown | not reported | not reported | not reported | not reported |

- Consequence for reading RUM: the first tap, scroll or key press freezes LCP
  at the largest element painted so far, usually the listing heading. A
  15-60 s sample therefore comes from a visit that stayed visible and
  untouched until the first card's picture appeared: a visitor who waited for
  the page. Visitors who scroll while the picture is still loading report a
  short LCP, so RUM understates how slow those loads were.
- The same holds on the real listing: with the 400k profile and touch scrolls
  starting one second after first paint (`JOURNEY=scroll`, n=3), LCP stayed
  at the heading, 5064-5252 ms (equal to FCP), against 13996 ms for the same
  page left untouched. The first card's picture loaded later in all three
  runs but was not reported.

## H2: background, prerender, bfcache and in-app loads. Not the cause

- Chromium exposes `visibility-state` entries; web-vitals uses them, so pages
  loaded in a background tab or prerendered report correctly (prerender
  subtracts `activationStart`; a bfcache restore starts a new measurement).
- WebKit has no `visibility-state` entries. If a Safari tab opened in the
  background is still loading when the visitor switches to it, the deferred
  library starts while the page is visible and the first paint, which waits
  for the tab to be shown, can be reported late. This is possible but not
  measured; it would affect every page type alike.
- In-app browsers that load a page before showing it would give a flat tail,
  but Facebook in-app traffic is a larger share on `/` (7.4 %) than on the
  listing (5.0 %) while `/` has one 30-60 s sample against the listing's 13.

## H3: real slow loads. Reproduced in the lab

Lab conditions: `scripts/perf/lcp_tail/arms.mjs`, Chromium 153 headless,
390×844 at DPR 3, cold context per run, production `/demonstrations` markup
frozen at 2026-12-11 13:40 Helsinki time (deployed commit `96d027cb`) and served to every
arm. Every subresource comes from a local mirror (`mirror_server.mjs`): the
deployed static files and app assets rebuilt from `96d027cb` (all hashed file
names and bytes match the frozen page), the pinned vendor files from npm
(byte-identical to cdn2), Google Fonts copied once by a private lab helper, and the card pictures
copied once from cdn2. Chromium resolves the production host names to
`127.0.0.1` only, so no run sends a request to production. Profiles:
**mobile** = the benchmark-protocol mobile profile (150 ms, 1.6 Mbit/s down,
4× CPU, effective connection type 4G); **400k** = 400 ms, 400 kbit/s, 6× CPU,
3G; **128k** = 800 ms, 128 kbit/s down, 6× CPU, 2G; **desktop** = 1440×900
at DPR 1, 40 ms, 10 Mbit/s, no CPU slowdown. Arm order rotates every
repetition; limits of the network model are in
`scripts/perf/lcp_tail/README.md` (bandwidth is shared equally between
requests, so the lab understates `fetchpriority` and overstates the cost of
any concurrent download).

**Replacement series.** These numbers replace an earlier series that loaded
its subresources from production on a contended lab host while an edge
challenge was active; that series is withdrawn. The replacement ran on
2026-12-11 from 14:45 to 17:40 Helsinki time through the shared lab
queue, one browser at a time. Every cell carries a label: a run is
PROVISIONAL when host load exceeded the lab limit or other browsers ran
beside the lab queue; a cell is VALID when at most one run in ten is
PROVISIONAL, and a difference is VALID only when both of its cells are.
PROVISIONAL cells will be repeated on a dedicated lab host. Runs were very
repeatable (p50 to max within 160 ms on mobile and 40 ms at 400k), no run
missed a mirrored file, and two runs cut short by a lab-queue stop are
excluded. Six generated previews lower on the page were stand-ins (other previews of the same size class, at most 8.7 KB
off the real files, which were copied afterwards). Where the 3G lazy-load
distance starts them during the first picture's download, this can shift the
400k and 128k times by a few hundred milliseconds at most, equally in every
arm, so the differences are unaffected.

The LCP element was the first card's picture in every mobile, 400k and 128k
run (a 61.5 KB, 1200×630 generated preview that day).

LCP decomposition, base arm, medians:

| Profile | LCP | TTFB | Resource load delay | Resource load time | Render delay | FCP | n | Label |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| mobile | 4424 | 489 | 910 | 3020 | 6 | 1412 | 15 | PROVISIONAL |
| 400k | 13356 | 1345 | 3062 | 8935 | 8 | 4420 | 15 | PROVISIONAL |
| 128k | 39576 | 2837 | 8654 | 28059 | 6 | 11516 | 4 | VALID |

- **Resource load delay**: the picture is `loading="lazy"`, so it is requested
  only after the render-blocking stylesheets have loaded and the page has been
  laid out, about when the heading paints (FCP).
- **Resource load time**: 61.5 KB needs 0.3 s at 1.6 Mbit/s and 1.2 s at
  400 kbit/s on its own; it took 3.0 s and 8.9 s because it shared the link
  with the app bundle (128 KB), Font Awesome webfonts (303 KB: brands 119,
  solid 159, regular 26), stylesheets, Google Fonts and the second card's
  picture.
- TTFB is modelled (see README); field TTFB p99 is about 3 s, adding up to
  that much on top.

Counterfactual arms, LCP p50/p95 and the median difference against base with
a bootstrap 95% interval (n=15 per arm):

| Arm | mobile p50 / p95 | Δ median (95% CI), label | 400k p50 / p95 | Δ median (95% CI), label |
| --- | --- | --- | --- | --- |
| base | 4424 / 4572 PROVISIONAL | | 13356 / 13380 PROVISIONAL | |
| **eager**: first card `loading="eager" fetchpriority="high"` (shipped) | 3616 / 3656 | −808 (−836, −784) PROVISIONAL | 11200 / 11232 | −2156 (−2160, −2128) PROVISIONAL |
| resized: uploaded originals replaced by 800 px copies | 4416 / 4448 | −8 (−32, 16) PROVISIONAL | 13328 / 13360 | −28 (−92, 0) PROVISIONAL |
| nofa: Font Awesome webfonts not loaded | 3736 / 3772 | −688 (−720, −668) PROVISIONAL | 10568 / 10612 | −2788 (−2820, −2748) PROVISIONAL |
| all: eager + resized + nofa | 3200 / 3240 | −1224 (−1256, −1208) PROVISIONAL | 9520 / 9524 | −3836 (−3840, −3812) PROVISIONAL |

The 128k profile (n=4) and desktop (n=15), with the `all` arm where it ran.
A bootstrap interval from 4 runs is not meaningful, so the 128k cells give
none:

| Profile, cache | base p50 / p95 | eager p50 / p95 | Δ median (95% CI), label | all p50 / p95 | Δ median (95% CI), label | n |
| --- | --- | --- | --- | --- | --- | ---: |
| 128k, cold | 39576 / 39672 VALID | 33580 / 33668 | −5952 (no CI at n=4) PROVISIONAL | 27960 / 28044 | −11574 (no CI at n=4) PROVISIONAL | 4 |
| desktop, cold | 1144 / 1176 VALID | 1128 / 1144 | −16 (−28, −8) VALID | — |  | 15 |

- With `eager` the load delay falls from 910/3062 to 18/29, but part of the
  gain is lost to a longer load time (3100/9822), because the picture now
  downloads alongside the stylesheets and the app bundle.
- `resized` changes nothing for this page: the first two cards had generated
  previews, and in this network model a picture smaller than its competitors
  finishes at the same time whether they are 114 KB or 1.79 MB. The earlier
  series' −644 came from serving those copies in-process, outside the
  throttling, which removed them from the link instead of shrinking them.
  Uploads matter when the upload itself is the LCP picture. With the
  1.79 MB upload of a card lower on the page served as an eager first card,
  LCP p50 was 14624 ms on mobile and 61704 ms at 400k; its 800 px WebP copy
  (64,644 bytes) brought that to 3764 ms (−10860, 95% CI −10868 to −10856)
  and 11496 ms (−50208, −50256 to −50196); the mobile cells are
  PROVISIONAL and the 400k cells VALID. Details and the JPEG arm are in
  `image-variants-design.md`. The 61.7 s at 400k is above the 60 s RUM ingest
  ceiling, so such loads are missing from the field data (see "Field evidence" and
  PR #1631).
- On desktop every card picture is requested at once and the LCP element is
  the second card's picture, so `eager` on the first card changes little
  (−16 ms). A warm second visit was not measured: Playwright turns the HTTP
  cache off while request routing is on, so such runs repeat a cold load.
- No single change in this lane reaches the targets on these profiles; the
  remaining time is TTFB plus bandwidth shared with the bundle, fonts and
  stylesheets, which belong to the critical-path and bundle lanes.

## H4: TTFB tail. Contributes, cannot explain alone

Listing mobile TTFB p95 is 950 and p99 3050 (28 days). The lab document TTFB
is modelled at 3 RTT plus the gzipped HTML transfer (491 on the mobile
profile, 1342 at 400 kbit/s). A 3 s TTFB moves every later step by 3 s, but
the 15-60 s values need the resource load time seen under H3.

## H5: edge challenges on `/`. Not the cause of the 28-day tail

The lead's hypothesis for the front page: while an edge challenge is active,
front-page visitors can be challenged. The challenge page runs none of the
site's scripts, and the page loaded after the challenge starts a new
navigation, so at most the re-request after the challenge could reach the
reported LCP.

Test: an edge challenge was active on three days of the window (from the
zone's audit log). If challenges made the front page's tail, its slow samples
would cluster on those days.

| Route, mobile | LCP samples | of which on those 3 days | LCP > 10 s | of which on those 3 days |
| --- | ---: | ---: | ---: | ---: |
| `/` | 2342 | 143 (6.1 %) | 26 | 0 |
| `/demonstrations` | 1709 | 136 (8.0 %) | 37 | 1 |
| `/city/*` | 2983 | 111 (3.7 %) | 14 | 1 |
| `/demonstration/*` | 2358 | 111 (4.7 %) | 17 | 1 |

About 1.6 of the front page's 26 slow samples would land on those days by
chance; none did. The days with the most slow samples on every route are
14-16 Nov (before the listing was server-rendered on 29 Nov) and 27 Nov (5 on
`/`, 5 on detail, 3 on city), the day of the slow Helsinki Cloudflare edge.
Daily granularity cannot exclude a small effect while a challenge is active.

## Why the listing more than `/`, city pages or detail

Not proven. Evidence for two contributing reasons, and one rejected:

1. **Patience on the listing.** The listing shows its heading, the filters
   and the first card's text early, so a visitor can read and wait without
   touching the page, which is exactly the visit that reports the late
   picture (see H1). Why `/` has a smaller tail was not measured: the one lab
   load of `/` received an edge challenge instead of the page and is
   discarded, and the deployed
   home page is server-rendered with its data, so an earlier guess that it
   reports less because it is client-rendered does not hold.
2. **Uploaded originals.** Card pictures prefer the organizer's upload over
   the generated 60 KB preview, and uploads are stored unresized. On
   2026-12-11 four of the first 12 listing cards had uploads of 1.79 MB
   (4080×1718), 428 KB, 236 KB and 153 KB, shown about 360 CSS px wide. The
   nationwide page 1 gathers the soonest events of every city, so it meets
   more of them than a single city's page; this was not measured over time.
3. **Rejected: auto-load starving the first picture.** Auto-load starts only
   after a scroll, and a scroll freezes LCP (H1), so later downloads cannot
   delay a reported LCP.

## Remaining work

Each item carries its lab effect and label from the tables above.

| Change | Owner | Lab effect (mobile / 400k) | Note |
| --- | --- | --- | --- |
| Card-size picture variants created at upload, with `srcset`, and a backfill for existing uploads | this lane: design in `image-variants-design.md`, implementation as a draft pull request; the backfill writes production storage, so it waits for the maintainer | none for the first card on 11 Dec (−8 / −28, PROVISIONAL); with an upload as the first card −10860 (PROVISIONAL) / −50208 (VALID) | The detail cover uses the same copies; the SSR lane measures it. |
| Font Awesome webfonts: subset to the icons used | `velocity-critpath`, PR #1643 (React host: a subset stylesheet and font of about 35 KB replace `all.css` and its three webfonts) | −688 / −2788 (PROVISIONAL) with the fonts removed entirely | 303 KB of fonts load before the first picture. The subset still loads about 35 KB, and the lab shares bandwidth equally, so the real gain is somewhat smaller. Flask templates still load the full set. |
| `preconnect` to `cdn2.mielenosoitukset.fi` | `velocity-critpath` (head) | not measured | Saves the connection set-up (DNS, TCP, TLS) on slow links, where it costs about 3 × RTT. |
| `Timing-Allow-Origin` on `cdn2` responses | done 2026-12-11 14:39 Helsinki time (Cloudflare response-header rule, by the lead with the maintainer's approval) | none (measurement) | RUM now sees request timings and the real render time of cross-origin pictures. |
| Field confirmation: read the LCP tail by `ect` and the overflow bucket after PR #1631 deploys | `velocity-rum` | | Expect the 15 s+ samples to come from 2g/3g connections; Safari sends no `ect`. |

No RUM change is needed for H1. The 60 s ingest ceiling is already handled by
PR #1631 (overflow bucket).

## Reproduction

Scripts and limits: `scripts/perf/lcp_tail/README.md`. Labelled lab rows:
`benchmark-results/20261211-lcptail-mirror.jsonl`; per-cell summary with
labels and intervals: `benchmark-results/20261211-lcptail-mirror-summary.json`
(both written by `label.py`). Experiment records:
`experiments/20261211-lcptail-stop-semantics.json`,
`experiments/20261211-lcptail-first-card-priority.json` and
`experiments/20261211-lcptail-counterfactuals.json`. The field tables come
from the export behind `baseline.json` (held by the lead, outside the
repository); the browser mix is a count over the origin access log, with no
addresses kept.
