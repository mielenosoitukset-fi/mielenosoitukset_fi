# Server-Timing on public pages

Owned by the VELOCITY TTFB lane. Every document the React host (`frontend/server.mjs`)
answers, redirects and error pages included, carries a `Server-Timing` header that splits
its server time. The code is `frontend/server-timing.mjs`; the session read is timed in
`renderPage` (`frontend/src/app/render.tsx`).

| Name | What it measures |
| --- | --- |
| `gate` | Lockdown status read (`/api/public-status`), when the one-second answer had expired |
| `session` | Session summary: `desc=shared` for the cached anonymous summary, `desc=private` for a Flask `/api/session` read |
| `api-home`, `api-list`, `api-detail`, `api-series`, `api-calendar`, `api-cities`, `api-organization`, `api-other` | Public API reads the render waited for, until response headers arrived. Several reads of one kind add up and say `desc="N reads"` |
| `fetch-other` | Any other server-side fetch |
| `render` | Time after the last read: React render and document assembly |
| `app` | Whole `renderPage` call |
| `total` | Request start to response headers in the host |

Rules: names come from a fixed list and values are durations in milliseconds with one
decimal. No identifiers, URLs, query values, cookie or account data appear in the header.
Reads started by an earlier request and shared through a cache are not counted for the
request that reuses them. Browsers expose the header to the page's own scripts through
`PerformanceNavigationTiming.serverTiming`; the RUM lane may record it.

Apache and Cloudflare add their own time before `total` starts, so field TTFB minus
`total` is network, edge and proxy time.

## Session reads and cookies

Only Flask's session cookie (`session`, configurable with `SESSION_COOKIE_NAMES` in
`deploy/public-app/environment`) makes a page read the session from Flask. Analytics,
Cloudflare and layout cookies, or an emptied session cookie, use the shared anonymous
summary like a request without cookies. Before this, any cookie cost a Flask round trip
(about 160 ms on `/tag` from Helsinki on 11 December 2026).
