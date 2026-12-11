# Edge caching of anonymous public HTML

Status: **built, off, waiting for maintainer approval.** Nothing in Cloudflare or
Apache has changed. The code ships switched off: the React host marks nothing and
the Go API sends no purges until the activation steps below are done.

## Why, and what it can win

The origin is not slow. Apache `%D` for every public HTML family stayed at or
below 24 ms at p99 on 10–11 December 2026 (152k requests, none public over 1 s; see
[ttfb-origin-tail.md](ttfb-origin-tail.md)). What a visitor waits for on a miss is the
Cloudflare edge to origin round trip plus the render. A cached page is answered by
the visitor's Cloudflare colo, which saves that round trip: expected TTFB on a hit
is about 20–40 ms in Helsinki against about 50 ms (p50) and 130 ms (p95) today for an
anonymous wired request from Finland.

The win is limited by hit rate. Each colo has its own cache, and the chance that a
page is warm is about `1 - e^(-rate × TTL)` per colo. The existing incident rule
(INC-2026-0002, anonymous `GET /`, 60 s) had 1,016 hits, 1,163 misses and 561
expired answers in 24 hours: a 37% hit rate on the busiest page. Rarely visited
detail pages and visitors from distant colos will mostly miss. Edge caching helps the
median and the busy pages; the p95/p99 tail is dominated by misses, cookie
visitors, mobile last-mile time, challenge pages and the bad November days, which
the other VELOCITY work addresses.

## Two keys

A page is cached only when both agree:

1. **The React host marks it.** `frontend/src/app/edge-cache.ts` decides, after the
   page has rendered, whether the response is the same for every anonymous visitor.
   Only then does it add `Cloudflare-CDN-Cache-Control: max-age=N` and `Cache-Tag`.
   Browsers still get `Cache-Control: no-store` and `Vary: Cookie`, exactly as today.
   Cloudflare consumes `Cloudflare-CDN-Cache-Control` and does not forward it.
2. **The Cloudflare rule passes it.** `deploy/cloudflare/public-html-cache-rule.json`
   makes allowlisted anonymous `GET` requests eligible, with edge TTL mode
   `bypass_by_default`: a response without a cache header is not stored. Flask
   pages on the same paths send no such header and are never stored.

Either key alone caches nothing. Turning either off restores today's behaviour.

## What may be cached

| Family (tag) | Routes | Notes |
| --- | --- | --- |
| `html-events` | `/`, `/demonstrations`, `/mielenosoitukset-tanaan[/…]`, `/calendar/…`, `/cities`, `/city/…`, `/tag/…`, `/organization/…` | Lists and cards of demonstrations |
| `html-demo-<id>` and `html-events` | `/demonstration/<id or slug>` | Detail page; the id tag comes from the rendered demonstration |
| `html-info` | `/info`, `/ohjeet`, `/privacy`, `/terms` | Static text, except the translations page |

Every response also carries the tag `html`. Every other route is explicitly `null`
in `EDGE_ROUTES` (a new route fails to compile until it is classified): forms,
account and authentication pages, pages with tokens in the path, series pages
(`/children?occurrence=`; their parents are not watched for changes), pride,
profile, status and all others.

A response is marked only when all of these hold:

- `GET` with status 200; never `HEAD`, never a redirect, error or 503 fallback;
- no Flask session cookie (`SESSION_COOKIE_NAMES`, `session`), and the session the
  page used is anonymous and not unverified;
- no `DNT: 1` (that page omits the analytics snippet, so it differs);
- not a private read (the contact form reads the session itself);
- public availability is open (no lockdown);
- the query is empty or holds only tracking parameters (`utm_*`, `fbclid`, `gclid`,
  `msclkid`);
- the page added no response headers except `X-Robots-Tag`, and none of them is
  `Set-Cookie` or `Cache-Control`.

The rendered HTML holds no per-request values: no CSRF token, no CSP nonce, no
visitor address (the address is used only for the private session read). Language
comes from the Flask session, not from `Accept-Language`, so an anonymous visitor
always gets the default language.

The Cloudflare rule repeats the main checks so a bug in the host cannot cache a
personalised page on its own: host `mielenosoitukset.fi`, `GET`, no cookie containing
`session` or `remember`, no `Authorization`, no `DNT: 1`, no `preview` in the query,
and the path allowlist above.

## Cache key and TTL

- Key: Cloudflare's default (scheme, host, path, query). Cookies are not in the key,
  which is why only responses identical for every anonymous visitor are marked.
  Tracking parameters make separate entries; that only lowers the hit rate.
- TTL: `EDGE_HTML_TTL` seconds, default 60, at most 600, and never past the next
  Helsinki midnight (the "today" pages and date labels change then).
- No stale serving: `disable_stale_while_updating` is on and the host sends no
  `stale-while-revalidate`. A purged or expired page is fetched again.
- Browsers: unchanged (`no-store`). A wrongly cached page can be removed at the edge
  by a purge; it can never be stuck in a browser.

## Purge

`go-api/edge_purge.go` purges by tag through the Cloudflare API. It runs only with
`EDGE_PURGE_ENABLED=on` plus `CLOUDFLARE_ZONE_ID` and `CLOUDFLARE_PURGE_TOKEN`;
otherwise every hook is a no-op.

| Trigger | Purged | Delay |
| --- | --- | --- |
| Flask cancels or restores a demonstration (`/internal/cache/demonstration`) | `html-demo-<id>`, `html-events` | 2 s debounce |
| Go's change watcher sees a new data fingerprint (publish, edit, moderation, any write) | `html-events` | watcher poll (~10 s) + 2 s |
| Public availability gate closes (lockdown) | everything | 2 s |
| Public app deploy (`deploy/public-app/deploy.sh`, `/internal/cache/edge-purge`) | `html` | 2 s |

Each flush first empties the React host's own short caches
(`/internal/cache/clear`, loopback only), then purges, and then schedules one
repeat purge after 65 s. The repeat outlasts the host's longest in-process cache
(60 s), so a page refilled from an old host copy during the purge is removed again.
A test fails if a host cache is ever made longer than the repeat.

Broad purges (those including `html` or `html-events`) are spaced at least 30 s
apart and coalesce everything that arrives meanwhile. That keeps the rate at about
two requests a minute at most, under the Free plan's purge limit (5 requests a
minute, bucket of 25). Purge by tag is available on all plans since April 2025.
Failed requests are retried after 1, 4 and 15 s; a purge that still fails is logged
as an error with the count of consecutive failures. Tags are sent in chunks of 30.

## Staleness bounds

| Event | Purge working | Purge failing |
| --- | --- | --- |
| Cancel or restore | ≤ ~5 s, repeated at 65 s | ≤ edge TTL (60 s) + host cache (≤60 s) |
| Edit, publish, moderation, unpublish | ≤ ~15 s, repeated at 65 s | ≤ edge TTL + host cache + watcher (~130 s) |
| Lockdown | host stops marking at once; edge emptied in ≤ ~5 s | cached pages may answer for ≤ edge TTL |
| Deploy | old pages gone ≤ ~5 s after the host is warm | old pages (old asset names) for ≤ edge TTL |
| Midnight | entries never live past Helsinki midnight | same |

With the default 60 s TTL even a total purge failure leaves no page stale for more
than about two minutes.

## Stampede protection

- Cloudflare collapses concurrent misses for the same key in a colo (verify at
  activation), so a burst on one page sends about one request per colo to origin.
- Behind it the host's own caches (30–60 s) and the Go API's in-process and Redis
  caches answer a miss without a database read in the common case.
- Purges are coalesced and spaced (above), so a burst of edits cannot purge the
  whole site repeatedly.
- The local load test (see `experiments/`) shows the origin path handling the
  peak HTML rate seen in the access logs with large headroom.

## Security analysis

- **Personalised output never cached:** session cookie visitors are excluded twice
  (host and rule); session-reading pages, forms and account pages are `null`
  routes; `Set-Cookie` or a page-set `Cache-Control` blocks marking; `Vary: Cookie`
  stays for any other cache.
- **Admin and authentication:** none of those routes is in the allowlist or marked.
  Requests with `Authorization` are excluded by the rule.
- **Cache poisoning:** only the path and query reach the key; the host ignores
  `X-Forwarded-Host` and other headers when rendering; unknown query parameters
  stop marking.
- **Purge endpoints:** `/internal/cache/clear` on the host answers only loopback
  `POST` requests without any forwarding header; `/internal/cache/edge-purge` on
  the Go API needs the cache token (an HMAC of the secret key) and only schedules a
  purge.
- **Token:** Cloudflare `Zone > Cache Purge` on this one zone, created by the
  maintainer, stored only in `config.yaml` and the Go API's mode 0600 environment
  file. Nothing logs or prints it.

## Tests

- `scripts/verify_public_host.mjs`: a property test over cacheable and never-cacheable
  paths × cookies (none, session, analytics) × DNT × GET/HEAD × lockdown × flag;
  detail tags; TTL midnight cap; the host cache clear; a spawned host with the flag
  off (no edge headers) and on (headers, tags, `no-store`, `Vary: Cookie`; none for
  HEAD, session cookie, DNT, redirects and `/status`); the clear route's loopback
  and forwarding checks.
- `go-api/edge_purge_test.go`: off or incomplete config sends nothing; coalescing,
  host clear before purge and one repeat; retries and failure reporting; broad purge
  spacing; tag chunking; invalidate route hook; deploy trigger route; lockdown purges
  once; the repeat outlasts every host cache.
- `tests/test_html_edge_cache_rule.py`: the rule is disabled in the repository,
  requires anonymous GET, uses `bypass_by_default` and no stale serving, and its
  path allowlist holds only public page paths (no admin, API, account, form or
  status paths) and covers the main listing and detail paths.
- `tests/test_go_api_environment.py`: purge settings are written only with
  `EDGE_HTML_PURGE: true` and both values; half or malformed values stop the deploy.

## Activation (needs the maintainer)

1. Create a Cloudflare API token with only `Zone > Cache Purge` on the
   mielenosoitukset.fi zone.
2. In production `config.yaml` set `EDGE_HTML_PURGE: true`, `CLOUDFLARE_ZONE_ID` and
   `CLOUDFLARE_PURGE_TOKEN`; deploy the Go API. Its log must say `edge purge: on`, and a
   token-authenticated `POST /internal/cache/edge-purge` must answer `"scheduled": true`.
3. Set `EDGE_HTML_CACHE=on` (and optionally `EDGE_HTML_TTL`) in
   `deploy/public-app/environment` through a pull request; deploy the public app.
   From the host itself, an anonymous request to `/` must show
   `Cloudflare-CDN-Cache-Control` and `Cache-Tag`; one with a `session` cookie must
   not.
4. In Cloudflare, create the cache rule from `public-html-cache-rule.json` and
   disable the INC-2026-0002 rule, which caches `/` without the host's consent.
5. Verify through Cloudflare from Finland, at most one request a second:
   second anonymous request is `cf-cache-status: HIT`; with a `session` cookie
   `DYNAMIC` or `BYPASS`; the client never sees `Cloudflare-CDN-Cache-Control`;
   browsers get `Cache-Control: no-store`; a test edit or cancel on a test
   demonstration turns its page to `MISS` within seconds. Also confirm that
   `Cloudflare-CDN-Cache-Control` wins over `Cache-Control: no-store` on this plan,
   that `Vary: Cookie` does not split or bypass the cache, and that Always Online is
   off.
6. Watch for a week: hit ratio by family, purge failures in the Go API log, field
   TTFB.

## Rollback

Any one step reverts it, fastest first:

1. Disable the Cloudflare rule (and purge everything once). Nothing else is cached.
2. Remove `EDGE_HTML_CACHE=on` from the host environment and deploy: no page is
   marked, so the rule stores nothing.
3. Set `EDGE_HTML_PURGE: false` and redeploy the Go API; revoke the token in
   Cloudflare.

Re-enable the INC-2026-0002 rule only if the home page needs its old protection.
