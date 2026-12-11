# Edge caching of anonymous public HTML

Status: **built, off, waiting for maintainer approval.** Nothing in Cloudflare or
Apache has changed. The code ships switched off: the React host marks nothing and
the Go API sends no purges until the activation steps below are done. Everything
that depends on the live Cloudflare zone (its existing rules, their order, zone
settings) is in a private activation checklist kept outside this public repository.

## Why, and what it can win

The origin is not slow. Apache `%D` for every public HTML family stayed at or
below 24 ms at p99 on 10–11 December 2026 (152k requests, none public over 1 s; see
pull request #1638). What a visitor waits for on a miss is the
Cloudflare edge to origin round trip plus the render. A cached page is answered by
the visitor's Cloudflare colo, which saves that round trip: expected TTFB on a hit
is about 20–40 ms in Helsinki against about 50 ms (p50) and 130 ms (p95) today for an
anonymous wired request from Finland.

The win is limited by hit rate. Each colo has its own cache, and the chance that a
page is warm is about `1 - e^(-rate × TTL)` per colo. The 60 s edge cache of
anonymous `GET /` that is already in place had 1,016 hits, 1,163 misses and 561
expired answers in 24 hours: a 37% hit rate on the busiest page. Rarely visited
detail pages and visitors from distant colos will mostly miss. Edge caching helps the
median and the busy pages; the p95/p99 tail is dominated by misses, cookie
visitors, mobile last-mile time, pages answered by edge protection and the bad
November days, which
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

In this design either key alone caches nothing, and turning either off restores
today's behaviour. The zone may already hold other cache rules that match some of
these paths (the front page has one today). Each existing rule must be checked with
Cloudflare Trace before activation, as the private activation checklist describes;
until then this statement holds only for the new rule and the host.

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
  `Set-Cookie` or `Cache-Control`;
- no API answer the page was built from came with `no-store`. The Go API sends it
  on a list copy that may predate the latest change (served while its reload runs);
  the page then gets `Cache-Control: no-store` and is not marked, and the host does
  not keep that answer in its own caches.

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
| Flask cancels or restores a demonstration, saves it (`Demonstration.save()`, used by the admin edit form and the MCP admin tools), merges two (both ids), records a moderation decision or its undo, or the daily series-break job cancels an occurrence (`/internal/cache/demonstration`; the route also drops the Go detail entry, marks Go's home, listing, city, calendar and series caches changed (at the first call of a burst and again before the reload, so reloads do not follow the call rate) and clears Redis. One run per burst starts 1 s after the burst's first call: it reloads the front page, the city directory, the lists visitors read (up to 24) and up to 8 changed calendar periods, and then clears Redis again) | `html-demo-<id>`, `html-events` | 2 s debounce, plus up to 30 s broad-purge spacing |
| Go's change watcher sees a new data fingerprint (document count or newest `updated_at`: a new or deleted demonstration, a Go submission, a series-break cancel) | `html-events` | watcher poll (~10 s) + the same |
| Public availability gate closes (lockdown) | everything | the same |
| Public app deploy (`deploy/public-app/deploy.sh`, `/internal/cache/edge-purge`) | `html` | the same |

Other writers change demonstrations directly in the database without
`Demonstration.save()` and without bumping `updated_at`: applying a change
suggestion, content version rollback, related-demonstration links, editor lists,
account erasure, city assignment and maintenance scripts. They trigger no purge: their pages refresh when the edge copy expires and the host and Go
caches have expired (see the bounds below). Moving such a writer to
`Demonstration.save()` or calling `invalidate_public_demo` from it removes the gap.

Each flush first empties the React host's own short caches
(`/internal/cache/clear`, loopback only), then purges, and then schedules one
repeat purge after 65 s. The repeat outlasts the host's longest in-process cache
(60 s), so a page refilled from an old host copy during the purge is removed again.
A test fails if a host cache is ever made longer than the repeat.

Broad purges (those including `html` or `html-events`) are spaced at least 30 s
apart and coalesce everything that arrives meanwhile. That keeps the rate at about
two requests a minute at most, under Cloudflare's purge rate limit. That limit
applies per account and is shared by every zone of the account; the private
checklist records the limit that applies.
Failed requests are retried after 1, 4 and 15 s; a purge that still fails is logged
as an error with the count of consecutive failures. Tags are sent in chunks of 30.

## Staleness bounds

`T` is the edge lifetime (`EDGE_HTML_TTL`, default 60 s, at most 600 s, never past
Helsinki midnight). `H` is the host's longest in-process cache (60 s). A purge waits
2 s, and a broad purge can wait up to 30 s more behind the previous one, so a working
purge lands within about 32 s.

| Event | Purge working | Purge failing |
| --- | --- | --- |
| Cancel, restore, save, merge, series-break cancel, moderation decision or undo | Detail page ≤ ~32 s. Front page, lists, cities and calendar ≤ ~32 s: a page built from an answer Go marks out of date is not edge-cached, so such an answer reaches single uncached requests only. One exception: a list copy stored in Redis before the run's mark (a read just before the mark, or during a burst whose later calls do not mark) can feed the purge's refill when the run's reload ends after the purge; the clear after the reload removes it from Redis and the repeat purge removes the page, ≤ ~69 s (≤ ~99 s for a Flask cancel, whose watcher purge waits behind the 30 s spacing). Series pages: the occurrence's own text ≤ ~32 s; its entry in the list of dates and the default occurrence ≤ 5 min + 30 s (host series cache) from the first read after the last clear, ~10 min + 30 s if a series load spanned the change | ≤ T + H; series list of dates as with a working purge |
| Flask's call to the Go API fails (Go down, timeout; Flask logs a warning) | nothing is invalidated or purged: the detail page ≤ T + H + the Go detail lifetime (up to 15 min); lists ≤ T + H + their Go lifetimes (front page refresh after 60 s, other lists 30 s to 5 min) | same |
| Other change the watcher sees (new or deleted demonstration, series-break cancel) | ≤ ~42 s (watcher poll + purge), repeated at 65 s | ≤ T + H + ~10 s |
| Direct database write that bumps neither `updated_at` nor calls the invalidate route | not purged: ≤ T + H + the Go cache lifetime (details up to 15 min) | same |
| Lockdown | host stops marking at once; edge emptied in ≤ ~32 s | cached pages may answer for ≤ T |
| Deploy | old pages gone ≤ ~32 s after the host is warm | old pages (old asset names) for ≤ T |
| Midnight | entries never live past Helsinki midnight | same |

With the default `T` of 60 s, a total purge failure leaves a cancelled or moderated
page stale for at most about two minutes; with `T` at its 600 s maximum, about
11 minutes.

The bounds assume the Go reload ends within the repeat purge (65 s). With a badly
degraded database it can end later, and a page refilled at the repeat from a copy
stored before the run's mark can then stay for up to `T` more.

Detail pages have one narrow race that predates this change: a Go detail load that
starts before the write and ends after the invalidation puts the old document back
with its 15-minute lifetime. Writers that bump `updated_at` are repaired by the
change watcher's refresh within seconds (unless it was spaced out); saves and
moderation decisions wait for the next refresh, up to 15 minutes.

Series pages are not edge-cached. Go keeps the answer it gives while a series list
reloads in Redis even though it may be old; a separate change (#1675) keeps such
answers out of Redis.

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
  the Go API is not proxied by the API virtual host (`ProxyPass /internal/ !`), needs
  the cache token (an HMAC of the secret key) and only schedules a purge.
- **Token:** Cloudflare `Zone > Cache Purge` on this one zone, created with the
  Cloudflare connector at that smallest scope, stored only in `config.yaml` and the
  Go API's mode 0600 environment file. Nothing logs or prints it. The purge client
  sends it only over HTTPS (plain HTTP is accepted only to `127.0.0.1` in tests).

## Tests

- `scripts/verify_public_host.mjs`: a property test over cacheable and never-cacheable
  paths × cookies (none, a signed-in session, a session cookie Flask reports as
  anonymous, analytics) × DNT × GET/HEAD × lockdown × flag;
  detail tags; TTL midnight cap; the host cache clear; a spawned host with the flag
  off (no edge headers) and on (headers, tags, `no-store`, `Vary: Cookie`; none for
  HEAD, session cookies including an anonymous one, DNT, redirects and `/status`);
  the clear route's loopback and forwarding checks.
- `go-api/edge_purge_test.go`: off or incomplete config sends nothing; coalescing,
  host clear before purge and one repeat; retries and failure reporting; broad purge
  spacing; tag chunking; invalidate route hook; deploy trigger route; lockdown purges
  once; the repeat outlasts every host cache; the API base must be HTTPS or exactly
  `127.0.0.1`.
- `tests/test_public_cache_hooks.py`: a save, a moderation decision and its undo
  each ask the Go API to drop the demonstration, after the write; failed decisions
  do not.
- `tests/test_html_edge_cache_rule.py`: the rule is disabled in the repository,
  requires anonymous GET, uses `bypass_by_default` and no stale serving, and its
  path allowlist holds only public page paths (no admin, API, account, form or
  status paths) and covers the main listing and detail paths.
- `tests/test_go_api_environment.py`: purge settings are written only with
  `EDGE_HTML_PURGE: true` and both values; half or malformed values stop the deploy.

## Activation (needs the maintainer)

Follow the private activation checklist. It names the zone's existing cache rules,
their order and which of them to keep or change, the zone settings to check first,
and the Trace checks. In outline:

1. Create a Cloudflare API token with only `Zone > Cache Purge` on this zone, with
   the Cloudflare connector.
2. In production `config.yaml` set `EDGE_HTML_PURGE: true`, `CLOUDFLARE_ZONE_ID` and
   `CLOUDFLARE_PURGE_TOKEN`; deploy the Go API. Its log must say `edge purge: on`, and a
   token-authenticated `POST /internal/cache/edge-purge` must answer `"scheduled": true`.
3. Set `EDGE_HTML_CACHE=on` (and optionally `EDGE_HTML_TTL`) in
   `deploy/public-app/environment` through a pull request; deploy the public app.
   From the host itself, an anonymous request to `/demonstrations` must show
   `Cloudflare-CDN-Cache-Control` and `Cache-Tag`; one with a `session` cookie must
   not.
4. Add the cache rule from `public-html-cache-rule.json` after the existing rules,
   as the checklist says, after checking each existing rule that matches these paths
   with Cloudflare Trace.
5. Verify through Cloudflare from Finland on `/demonstrations` and a detail page, at
   most one request a second: the second anonymous request is
   `cf-cache-status: HIT`; with a `session` cookie `DYNAMIC` or `BYPASS`; the client
   never sees `Cloudflare-CDN-Cache-Control`; browsers get
   `Cache-Control: no-store`; `Vary: Cookie` does not split or bypass the cache; a
   test cancel on a test demonstration turns its page to `MISS` within about 32 s.
6. Watch for a week: hit ratio by family, purge failures in the Go API log, field
   TTFB.

## Rollback

In this order:

1. Disable the new cache rule. Nothing more is stored at the edge.
2. Remove `EDGE_HTML_CACHE=on` from the host environment and deploy: no page is
   marked.
3. Wait `T` (`EDGE_HTML_TTL`), so every copy stored before step 1 has expired or been
   purged.
4. Set `EDGE_HTML_PURGE: false`, redeploy the Go API and revoke the token.

Turning purging off before caching would leave cached pages with no invalidation.
Any zone rule or setting changed at activation is restored as the private checklist
says.
