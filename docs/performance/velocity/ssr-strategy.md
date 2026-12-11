# VELOCITY: server rendering strategy for the client-rendered routes

Owner: the SSR / early-content lane. Written 11 December 2026 (Europe/Helsinki).

Goal: the first HTML response carries the information a visitor came for, so
the largest contentful paint does not wait for JavaScript and the page does not
move when data arrives. Targets are the mission's: field p95 LCP at most
1500 ms, CLS p95 at most 0.10 (0.05 on the event page), TTFB p95 at most 350 ms.

## Where the routes stand

Field numbers are the 7-day window 5–11 December 2026 from `baseline.json`,
given as p75 / p95 with n in brackets.

| Route | In the HTML before this work | Field LCP mobile (ms) | Field CLS mobile | Field CLS desktop |
| --- | --- | --- | --- | --- |
| `/demonstration/:id` and series | head only | 1300 / 3100 (815) | 0.28 / 0.39 (401) | 0.23 / 0.33 (201) |
| `/mielenosoitukset-tanaan` | shell; data inlined in the bootstrap | 1200 / 2500 (117) | 0.01 / 0.01 (63) | 0.01 / 0.01 (18) |
| `/calendar/` | shell; month summary read | 1100 / 1900 (255) | 0.01 / 0.38 (141) | 0.01 / 0.15 (99) |
| `/` | shell; card batch inlined | 1150 / 2300 (566) | 0.01 / 0.07 (308) | 0.01 / 0.03 (147) |
| `/submit` | no-JavaScript fallback form | 1050 / 1050 (7) | 0.01 (1) | 0.08 (6) |

The event page is the worst route for layout shift, in the field and in the
lab. Its body was painted by the browser after the bundle ran, so the footer
first painted near the top of the viewport and the event then pushed it down.
In the lab the largest shift is always `footer.public-site-footer`.

## Why each route is client-only, and what it needs

### Event page (`/demonstration/:id`, `/demonstration/:parent/children`)

The host already reads the full public event before the first byte
(`/api/demonstrations/<identifier>`, cached for 60 s) to write the title,
canonical, JSON-LD and robots tags, and to answer 404, 301 or 503. Only the body
was missing. It was client-only because:

- `DetailScreen` read `window.location` for its route state and login links;
- the description was sanitized with the browser's `DOMParser`;
- the countdown and the "today"/"tomorrow" date labels read the clock during render;
- the linked events were fetched after mount and pushed the page down.

Data: the event payload (already read), `/api/demonstrations/<id>/related`, and
for series pages `/api/series/<parent>` (already read).

### Today (`/mielenosoitukset-tanaan`)

The host already awaits today's listing page and inlines it in the bootstrap,
but renders no markup: `TodayScreen` is a lazy chunk rendered in the browser.
Nothing in the screen needs the browser before its first render apart from the
lazy boundary, so the listing pattern applies directly (`serverPage` on the
server; the client imports the chunk and hydrates).

### Calendar (`/calendar/`)

The host reads the month summary (`/api/calendar/<year>/<month>`) and, only for
`?day=` links, that day's events. The month grid and the agenda render in the
browser. The CLS lane measured `/calendar/?day=12#calendar-agenda` at 0.21 on
every desktop run: the fragment scroll and the client render land in the same
frame. Data: the month summary (read) and the selected day's events (read for
`?day=`; for the default view, the current day can be read in parallel with the
summary).

### Front page (`/`)

The card batch is read (cached for 30 s) and inlined; `HomePage` renders in the
browser. It already has the best CLS of the client-rendered routes, because the
cards arrive in one commit after core CSS. Server-rendering it while core CSS
still loads asynchronously would paint unstyled cards first and regress CLS, so
it waits for the critical-path lane's non-async core CSS.

### Submit (`/submit`)

The wizard uses a rich-text editor and restores a saved draft from
`localStorage` on mount. The server cannot know the draft, so a full server
render would either mismatch on hydration or flash an empty form before the
draft. The no-JavaScript fallback form is already in the HTML. Only a static
shell (heading, step list, introduction) can be server-rendered safely.

## Options compared

| Option | What it would give here | Evidence | Verdict |
| --- | --- | --- | --- |
| `renderToString` with data the host already reads, then `hydrateRoot` | The body in the first response, with no extra origin read for detail, today and home, and one optional read for linked events and the calendar day | Detail, series, today and calendar already await their reads before the first byte. Listing pages have used this pattern since 29 November 2026; their 7-day field CLS p75 is 0.01. RENDER_COST | **Chosen** for detail, today, calendar and home |
| Streaming (`renderToPipeableStream`) | Send the head before the data | The status code (404, 301, 503), canonical, robots and JSON-LD all need the event first, so nothing useful can be flushed before the read. Origin time is already small: Apache `%D` p99 is at most 24 ms on every public HTML family (TTFB lane, 10–11 December) | No gain for the added complexity |
| Prerender or edge HTML cache | TTFB served from the edge | HTML is `no-store` with `Vary: Cookie` because the header shows session state. Caching anonymous HTML at Cloudflare is a production change on the blocker list and belongs to the TTFB lane | Out of scope for this lane; compatible with server rendering if approved |
| Selective hydration | Hydrate the essential part first | React 19 already hydrates Suspense boundaries independently. The map is a lazy boundary with a reserved 290 px box | Used where boundaries exist; no extra work |
| Progressive enhancement (HTML first, JavaScript adds behaviour) | A readable page without JavaScript | Server rendering gives this on the chosen routes; the event page's no-JavaScript summary becomes a one-line notice | Follows from the chosen option; submit keeps its fallback form |

## Rules every server-rendered route follows

- **Bounded reads; failure degrades.** Every server read has a timeout and a
  cache. A failed optional read (linked events, 250 ms) leaves that part to the
  browser. A payload the page's parser rejects, or a render that throws, falls
  back to the previous browser-rendered page, and the error is logged.
- **Hydration matches the server.** The first client render uses exactly the
  server's data: the bootstrap carries the event, the linked events, the server
  clock and the rendered address. Rich text is the API's `description_html`,
  sanitized in Go with an HTML parser; 120 of 120 sampled public descriptions
  give the same DOM as the browser sanitizer, so React never has to compare
  it. Text that depends on the clock updates after hydration, with
  `suppressHydrationWarning` on those nodes only. A Playwright check on
  Chromium and WebKit confirms that the server's nodes survive hydration and
  that React reports no hydration error.
- **Optional widgets load independently, with space reserved.** The map keeps a
  fixed 290 px box while its chunk loads, and linked events are in the HTML.
- **SEO, canonical, JSON-LD, tracking and noscript rules stay the same.** This
  lane does not edit `headMarkup`.

## Order and status

1. Event and series pages: `description_html` in the Go API (#1630), then the
   server-rendered page. Result: DETAIL_RESULT
2. Today: the listing pattern (`serverPage`, and the chunk imported before
   `hydrateRoot`).
3. Calendar: the month grid and agenda on the server, with the current day's
   events read in parallel with the month summary. This also removes a layout
   shift the CLS lane measured: `/calendar/?day=12#calendar-agenda` shifts 0.21
   on desktop on every run because the browser scrolls to the fragment in the
   same frame as the client render, and the field desktop calendar median is
   0.13 over 28 days.
4. Front page: after the critical-path lane makes core CSS non-async.
5. Submit: a static shell only.

Each step is measured with `scripts/perf/bench.mjs` before it ships: 15
interleaved runs per profile and cache state, on the mobile and desktop
profiles.

## Findings for other lanes

- **Event images are served at full size.** The uploaded cover in the lab
  set is a 1,786,713-byte JPEG. On the mobile profile it is the LCP element
  and takes about 12.5 s to arrive, with or without server rendering. Serving
  responsive sizes is the largest remaining LCP lever on event pages with an
  image; the LCP-tail lane is preparing card and detail image variants.
- **The bundle lane's route chunks** (`routeScreen`) need a preload on the server
  before `renderToString` and before `hydrateRoot` on the client once the event
  page is server-rendered; the bundle lane's contract already says so.
- **A local lab still reaches production.** Pages from a local host reference
  `cdn2.mielenosoitukset.fi` for the Bootstrap stylesheet, the web-vitals script
  (when the session enables site analytics) and a default avatar, so every cold
  lab load fetches them from the CDN. The measurements here serve those files
  from a local mirror (Bootstrap 5.3.0 and web-vitals 6.2.2 from npm) through a
  proxy that rewrites the origin for both arms, and block the production zone in
  the browser as a safety net.
