# CLS attribution (VELOCITY layout-stability lane)

Date: 2026-12-11. Lane: `cls`. Targets: field CLS p95 at most 0.10 site-wide and
at most 0.05 on `/` and the demonstration detail page.

## Summary

- The demonstration detail page is the one route that is bad in both the field
  and the lab. Its main shift was the footer: it showed above the fold while
  the event loaded and was pushed off screen when the event arrived (0.51 on
  mobile, 0.26 on desktop, every run). This lane fixed it, together with the
  gallery image that pushed the description down (0.036 to 0.054). Lab detail
  CLS went from 0.563 to 0.026 on a phone and from 0.293 to 0.001 on desktop
  (medians, 15 interleaved runs each).
- Listing, city, tag, today and cities pages are stable in the lab, including
  while filters fetch. Their 28-day field numbers mostly predate the fixes of
  2026-11-29; the 7-day window shows them at p75 0.01.
- The remaining shifts above 0.01 belong to other lanes: the Montserrat font
  swap and the late async stylesheets (critpath), and the calendar day links
  (ssr). The font swap alone is 0.024 to 0.026 on detail, half of the 0.05
  target, so the field margin on detail depends on the font fix.

## Method

- Tool: `scripts/perf/cls_trace.py`. It records `layout-shift` entries with their
  sources from a `PerformanceObserver` that is installed before any page script,
  and computes CLS with the web-vitals session windows (1 s gap, 5 s cap,
  shifts after input excluded).
- Browser: Playwright Chromium 1208, headless, a new context per run, HTTP cache
  disabled through CDP.
- Profiles:
  - mobile: 390x844, device scale factor 3, 4x CPU slowdown, 150 ms RTT,
    1.6 Mbit/s down.
  - desktop: 1440x900, no CPU slowdown, 40 ms RTT, 10 Mbit/s.
- Server: the React host built from the branch under test, on the local
  machine. The runs in this record read real event data from the public API.
  The trace tool no longer allows that: it now expects a fixture API (see
  Reproduce). These runs also loaded the real cdn2 Bootstrap 5.3.0 stylesheet;
  the tool now serves the repository's vendor copy instead, which is 5.3.3
  (same major and minor version). Anonymous loads matched production: `/calendar/` on mobile
  measured 0.030 locally and 0.028 on production.
- Scenarios: cold load until the page is quiet for 3 s; optional filter typing
  with network latency raised to 800 ms; optional scrolling through the
  listing pages.
- Each shift of 0.01 or more is attributed by its largest source node and by
  the resources that finished in the 1.5 s before it.

## Field data: use the 7-day window

Source: `baseline.json` (pulled 2026-12-11 11:10 UTC). The listing fixes
(ab225b7c, a `100svh` reservation for the list) and listing SSR (afffd2ed)
landed on 2026-11-29. The 28-day window starts on 2026-11-14, so for listings it
mostly measures the code before those fixes. The 7-day window is 2026-12-05 to
2026-12-11.

| Page type | Device | 28d p95 (n) | 7d p75 | 7d p95 (n) | 7d p99 |
|---|---|---|---|---|---|
| demonstration | desktop | 0.40 (766) | 0.23 | 0.33 (201) | 0.43 |
| demonstration | mobile | 0.38 (1179) | 0.28 | 0.39 (401) | 0.44 |
| calendar | desktop | 0.33 (447) | 0.01 | 0.15 (99) | 0.17 |
| calendar | mobile | 0.49 (594) | 0.01 | 0.38 (141) | 0.50 |
| city | desktop | 0.50 (417) | 0.01 | 0.17 (136) | 0.86 |
| city | mobile | 0.51 (1663) | 0.01 | 0.01 (827) | 0.45 |
| demonstrations | desktop | 0.56 (417) | 0.01 | 0.08 (104) | 0.84 |
| demonstrations | mobile | 0.65 (1059) | 0.01 | 0.04 (260) | 0.07 |
| tag | desktop | 0.13 (216) | 0.01 | 0.04 (74) | 0.85 |
| today | mobile | 0.50 (202) | 0.01 | 0.01 (63) | 0.06 |
| index | desktop | 0.03 (577) | 0.01 | 0.03 (147) | 0.07 |
| index | mobile | 0.06 (1319) | 0.01 | 0.07 (308) | 0.16 |
| site | all | 0.47 (9271) | 0.01 | 0.29 (2856) | 0.44 |

The value 0.01 is the first histogram bucket (at most 0.01), not zero. Only the
detail page has enough 7-day samples for a p95 (at least 400). No route has
enough for a p99 (at least 2000), so the 0.84 to 0.86 desktop tails on city,
demonstrations and tag are not evidence yet. Field CLS is Chromium-only; Safari
sends none.

A sibling investigation (`rum-desktop-anomaly.md` in the mission notes) found
that most desktop beacons on tag, organization and calendar came from one
crawler's renderer. Whether the desktop tails come from that crawler is a
guess; it has not been checked for CLS.

## Lab results per route (before this lane's change)

Cold cache, two runs per route and profile unless noted. Values are the page's
CLS; the listed shifts are each at least 0.01.

| Route | Profile | CLS | Shifts at least 0.01: element, cause | Owner |
|---|---|---|---|---|
| `/demonstration/:id` | mobile | 0.51 to 0.56 | `footer.public-site-footer` 0.509: visible while the event loads, pushed down when it arrives. `main` 0.036 to 0.054: gallery image without a reserved box pushes the description down. `main` 0.026: the h1 wraps from one to two lines when Montserrat arrives (34 to 67 px high at the moment `document.fonts` reports Montserrat loaded). | cls (footer, gallery); critpath (font) |
| `/demonstration/:id` | desktop | 0.26 to 0.30 | `footer` 0.242 to 0.262 (same cause). `main` 0.036 gallery. `main` 0.026 font swap on some events. `body` 0.006: body margin goes from 8 px to 0 when the async stylesheet arrives. | cls; critpath |
| `/calendar/?day=N#calendar-agenda` | desktop | 0.21 every run | `footer` 0.21: `<body>` is the page scroller. The client render and the browser's scroll to the fragment land in the same frame, so the footer's scroll-compensated old position (y=96) is inside the viewport and it appears to move 642 px. | ssr (render the month and agenda on the server) |
| `/calendar/?day=N#calendar-agenda` | mobile | 0 | none | |
| `/calendar/` | mobile | 0.030 | `main` 0.031: heading font swap | critpath |
| `/calendar/` | desktop | 0.001 to 0.006 | none | |
| `/tag/palestiina` | mobile | 0.028 | `section.public-demonstration-list` 0.028: heading font swap | critpath |
| `/cities` | mobile | 0.023 | `main` 0.023: heading font swap | critpath |
| `/submit` | mobile | 0.017 | `main` 0.017: font swap during hydration | critpath |
| `/demonstrations`, `/city/:slug`, `/mielenosoitukset-tanaan` | both | 0 to 0.004 | none in most runs. On desktop, 0.014 to 0.024 in some runs: header links grow from 42 to 48 px when the async Bootstrap stylesheet arrives after first paint (a timing race). | critpath |
| `/demonstrations` | desktop, scrolling | 0.029 | `main` 0.029 when the list window moves from page 6 to page 7 | cls (below 0.05; not changed) |
| `/` | mobile / desktop | 0.004 / 0.008 | none | |

Production spot checks (one run each, 2026-12-11) agreed: detail 0.42 mobile
and 0.30 desktop with the same footer shift, `/calendar/` 0.028 mobile,
`/demonstrations` 0.036 desktop (body margin and header at 284 ms).

Not traced: `/organization/:id` and warm-cache loads.

## Listing filters stay stable while they fetch (task 3)

With network latency raised to 800 ms while filtering, typing into the
search and pressing Enter shifted at most 0.004 on `/demonstrations`, `/city/helsinki`,
`/tag/palestiina` and `/mielenosoitukset-tanaan`, on both profiles. Going back
from a detail page and using browser back and forward between filter states
shifted 0. The fixture-based check (see Regression check) confirms this:
filtering shifts 0 on the listing at both widths. The existing
`min-height: 100svh` on `.public-react-list` and the
`ROUTE_PLACEHOLDER` for route fallbacks already keep the page height. The
screen-reader announcements are unchanged. No code change was needed.

The old `attachListing` controller (`frontend/src/components/listings/controller.tsx`)
is only used by Flask templates (`organizations/details.html`,
`_layouts/demonstration-list.html`, `pride-nakyvaksi/index.html`), not by the
public React routes measured above.

## What this lane changed

In `mielenosoitukset_fi/static/css/public-detail.css`:

1. The detail container keeps at least the viewport's height
   (`min-height: 100svh`) in every state, so the footer stays below the fold
   until the event arrives. Content is not hidden, and the page still grows
   with its content. Embedded previews are excluded. Trade-off: a short event
   now shows blank space above the footer on a tall screen; that is accepted
   for the CLS gain.
2. The gallery image reserves a 4:3 box (`aspect-ratio: auto 4 / 3`) until the
   browser knows the picture's real size, then uses the picture's own ratio.
   The existing height caps (530 px, 400 px on phones) still apply.

The detail stylesheet's cache version changed to `20261211-cls-2`. The island
assets include `public-detail.css`, so they need a rebuild when it changes.
Before the route split (#1629) the app bundle (`app-*.css`) carried a copy
too, and a lab run against an old app bundle measured the old rule even when
the stylesheet on disk was new.

### The gallery: which box

Of 235 upcoming events, 5 had an uploaded picture (the others use generated
previews, which the detail page does not show as a gallery): 3 portrait
posters (ratios 0.61 to 0.82) and 2 wide banners (2.37 and 2.38). No single
ratio fits both, so three boxes were measured on a portrait poster
(6b1b9a…, 0.82) and a wide banner (6b16e57…, 2.37). Mobile CLS of the whole
load, median; desktop was 0.001 or less for all three.

| Box | Poster | Banner | Notes |
|---|---|---|---|
| none (before) | 0.563 | 0.574 | includes the footer shift |
| fixed 4:3 frame, `object-fit: contain` | 0.000 (n=8) | 0.024 (n=9) | font swap only; shrinks a poster to 202 of 356 px wide on a phone, so its text gets small. Rejected. |
| `auto 4 / 5` | 0.000 (n=4) | 0.046 (n=4) | the banner's box shrinks from 400 to 150 px and brings the description into view (0.021) |
| `auto 4 / 3` (kept) | 0.000 (n=15) | 0.034 (n=15) | the banner's box shrinks from 267 to 150 px (0.010) plus the font swap |

On a phone the gallery starts 640 to 711 px from the top of the first screen
in these pages, so a 4:3 box (267 px) already puts the description below the
fold. A poster that then grows to 400 px moves nothing in view. A banner that
shrinks to 150 px brings the description up by 117 px instead of 250 px. With
little text above the gallery, or for a reader who has already scrolled, a
growing poster can still move visible content.

The shift-free fix is to store the width and height when a picture is
uploaded (`utils/s3.py` already opens it with Pillow), pass them through the
Go payload and render `width` and `height` on the `img`. Existing pictures
would need a backfill, which writes production data. That is a separate
change.

## Before and after

Interleaved runs (ABBA) on the same machine, 15 per row and build; the
baseline is main at 96d027cb. The machine was heavily loaded during these runs
(load average well above its CPU count), so the numbers are provisional until
a rerun on a quiet lab machine. The footer shift does not depend on timing,
and the deterministic fixture check backs it (0.509 before, 0 after, see
Regression check). The small remainders (0.026, 0.034) do depend on timing.
Full record:
[`experiments/20261211-cls-detail-footer-gallery.json`](experiments/20261211-cls-detail-footer-gallery.json).

| Route | Profile | Before p50 (p95) | After p50 (p95) | Median change, 95 % CI |
|---|---|---|---|---|
| detail, 4 events rotated¹ | mobile | 0.563 (0.574) | 0.026 (0.046) | −0.537 [−0.563, −0.510] |
| detail, 4 events rotated¹ | desktop | 0.293 (0.298) | 0.001 (0.027) | −0.293 [−0.293, −0.262] |
| detail, portrait picture | mobile | 0.563 | 0.000 | −0.563 |
| detail, portrait picture | desktop | 0.298 | 0.001 | −0.298 |
| detail, wide picture | mobile | 0.574 | 0.034 | −0.540 |
| detail, wide picture | desktop | 0.293 | 0.001 | −0.293 |
| `/` | mobile / desktop | 0.004 / 0.008 | 0.004 / 0.008 | 0 |
| `/demonstrations` | mobile / desktop | 0.000 / 0.001 | 0.000 / 0.001 | 0 |

¹ Measured with the 4:5 gallery box (d9ebb394); the two events without a
gallery are unaffected by that rule, and the two with one are measured again
on the final rule in the rows below. The remaining 0.024 to 0.027 on detail is
the Montserrat font swap.

## Can detail reach 0.05?

In the lab, yes: after this change detail is at most 0.046 on a phone and
0.027 on desktop. Almost all of what remains is the Montserrat font swap
(0.024 to 0.026 on events whose title wraps differently in the fallback font).
That is half of the 0.05 target on its own, so in the field any further shift
(a wide uploaded picture adds about 0.010, a late stylesheet 0.006 to 0.024)
takes a page close to or over it. The critical-path font fix is what gives the
detail page a margin. Server-rendering the detail page (ssr lane) paints the h1
before the font arrives, so the font swap can then land after first paint more
often.

The field effect of this change shows in `web_vitals_daily` once it is
deployed; the 7-day window needs about a week of new samples.

## Owned by other lanes

- critpath: Montserrat from Google Fonts with `display=swap`, imported from
  `style.css`. On client-rendered routes the font is only requested once a
  heading paints, so the swap lands late. Options include preloading the font,
  a metric-matched fallback (`size-adjust`) or self-hosting.
- critpath: async `style.css`, Bootstrap and Font Awesome. When they arrive
  after first paint, body margin (0.006) and header link height (0.014 to
  0.024 on desktop listings) change.
- ssr: calendar day links (0.21 on desktop). Rendering the month and agenda on
  the server removes the shift; the server already loads the day's events for
  `?day`.

## Unexplained

- Mobile calendar field p95 0.38 (n=141). The lab shows 0 for day links on
  mobile and 0.030 for `/calendar/`.
- Desktop p99 tails of 0.84 to 0.86 on city, demonstrations and tag (n=74 to
  136, far below the p99 minimum).

## Regression check

`scripts/perf/checks/cls.mjs` (added in #1665, on top of the harness in #1628;
not in this pull request) is a plug-in for the velocity-bench harness
(`scripts/perf/budgets.mjs`). It loads `/`, the listing and the detail page
on the fixture stack at 390 and 1440, with fixed API and image delays, blocks
all third-party requests (so the font swap is not covered), and fails when the
median CLS of three runs exceeds the route's budget. It lands in its own pull
request on top of the harness.

## Reproduce

Start each host with `PUBLIC_API_BASE` and `PUBLIC_API_LOCAL` pointing at a
fixture API, such as the harness fixture stack in `scripts/perf/fixtures/`.
The trace tool runs against loopback hosts only. Its browser cannot resolve
any mielenosoitukset.fi name and blocks service workers. It serves the cdn2
Bootstrap stylesheet from the vendor copy (5.3.3), aborts every other request
to a mielenosoitukset.fi host (the cdn2 Bootstrap script that Flask pages load
stays aborted) and every analytics beacon, and stops if a page
calls the production API. Run it through the shared lab queue, one browser at a time.

```sh
python scripts/perf/cls_trace.py --base http://127.0.0.1:8091 \
  --baseline http://127.0.0.1:8092 \
  --routes "/demonstration/<id-a>|/demonstration/<id-b>,/,/demonstrations" \
  --profiles mobile,desktop --runs 15 --output cls.json
```

`--baseline` alternates the two builds run by run (ABBA). `--search ilmasto`
adds the filter scenario, `--interaction-latency 800` raises network latency
during it, and `--scroll` adds the scrolling scenario.
