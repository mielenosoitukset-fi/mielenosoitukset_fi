# Architecture findings

Each item says how it was checked. "Checked" items were observed on
production on 2026-12-11 (deployed main around `96d027cb`) unless stated.

## Request path

- Cloudflare (HEL edge) → Apache → React SSR host (Node, `frontend/server.mjs`)
  for migrated public GETs; Go public API for `/api/*` reads; Flask (Gunicorn,
  eventlet) for admin, auth, writes, pageview and Web Vitals ingestion. MongoDB
  and Redis on the same VM. Checked: `docs/react-ssr-app.md`, response headers.
- Every public HTML response is `cache-control: no-store`, `vary: Cookie`,
  `cf-cache-status: DYNAMIC`: each navigation reaches origin. Checked: curl.
- Origin HTML from Helsinki (new TLS connection per request): `/`, `/city/*`,
  `/today`, `/calendar/`: 40-50 ms median; `/tag/palestiina`: ~120 ms; with a
  dummy `Cookie` header `/tag` ~210 ms. Checked: 8 interleaved curls each.
- Listing links point to `/demonstration/<slug>`, which can answer
  `301` to `/demonstration/<id>/children?occurrence=<slug>` (recurring
  series). That redirect is part of field TTFB on the main click path.
  Checked: `/demonstration/tulitauko-nyt-85`.

## Server rendering coverage

Essential text in production HTML (script and noscript stripped):

| Route | SSR text |
| --- | --- |
| `/` | none (client-rendered) |
| `/demonstration/:id` | none |
| `/mielenosoitukset-tanaan` | none |
| `/calendar/` | none |
| `/submit` | none |
| `/demonstrations`, `/city/:city`, `/tag/:tag`, `/cities` | yes |

`/city/<empty city>` correctly renders the empty state; the load-error box in
the same markup is `hidden`.

## Critical resources (`/demonstrations`, gzip/br transfer)

| Resource | Transfer | Raw |
| --- | ---: | ---: |
| `app-*.js` | 127 KB | 442 KB |
| `esm-*.js` | 14 KB | 50 KB |
| other app chunks | ~13 KB | |
| Font Awesome `all.css` (+ webfonts) | 32 KB | 157 KB |
| Bootstrap 5.3 CSS (cdn2) | 31 KB | 233 KB |
| `user-workspace.css` | 14 KB | 78 KB |
| `style.css` + 5 `@import`s | 3 KB + imports | |
| Google Fonts: Inter (link) + Montserrat (`@import` twice in `style.css`) | | |

- `style.css`, Font Awesome and Bootstrap load asynchronously
  (`rel=preload` + `onload` swap). The page can paint before them, then
  re-layout when they arrive: CLS suspect on slow connections.
- `style.css` `@import`s chain a discovery waterfall and pull third-party
  Google Fonts CSS before fonts can load.

## Field data (28 days to 2026-12-11)

See `baseline.json`. A CLS percentile of 0.01 there means "at or below
0.01" (first bucket), not zero. Notable:

- Desktop is slower than mobile at the median on `/tag` (TTFB p50 900 vs
  200 ms), `/organization` (800 vs 300), `/calendar` (500 vs 150). Network
  cannot explain that. Candidates: signed-in (cookie) request path, an
  automated non-bot-UA client, or desktop-only page variants. Unresolved.
- CLS samples are about half of TTFB samples (mobile 6160 vs 12618): Safari
  has no Layout Instability API, so iOS visitors are absent from CLS.
- Demonstration detail desktop CLS p50 0.20 (only 12% of views at or below
  0.01, the first histogram bucket): systematic, reproducible.
- Calendar desktop CLS p50 0.13.
- Listing CLS p99 0.95-1.0. Filter interactions replace the list after a
  fetch; shifts more than 500 ms after input count toward CLS.
- Listing mobile LCP p99 is in the 15-30 s bucket.

## Web Vitals pipeline

- Client: `static/js/site_analytics.js` with `web-vitals` 6.2.2 IIFE from
  `cdn2` (deferred, SRI). Metrics buffered with `reportAllChanges`, flushed on
  `visibilitychange: hidden` / `pagehide`, at most once per metric per page
  visit (reset on bfcache restore). After the first hidden flush, later CLS/INP
  growth in the same visit is not sent.
- Server: Flask `/api/analytics/vitals` → `web_vitals_daily` (date, page_type
  from Referer, device from UA). Fixed buckets; nearest-rank upper bounds.
- Not recorded: navigation type, connection type, release/commit, TTFB
  sub-parts, LCP element/resource timing, CLS source. Abandoned loads before
  the deferred library runs never report.
