# Public Go API: first read-only slice

## Event beacon: `POST /api/analytics/event`

Step 1 of the write migration. The existing JSON Blob callers are
`frontend/src/app/ListingScreen.tsx`, `OrganizationScreen.tsx`, `PrideScreen.tsx`
and the Flask base template's `static/js/site_analytics.js`. Requests use
`{event, resource_id?}`; form mappings remain supported, unknown keys ignored.
Only `map_interaction`, `external_link` and `demo_search` are accepted. Values
are string-coerced and stripped; resources are truncated to 200 Unicode
characters and omitted if empty. There is deliberately no new 1,024-byte body
cap or dedicated rate limit: those proposal changes are not part of parity.

Missing Referer is allowed for map/external events. A present hostname must
match the request hostname, case-insensitively, ignoring port and scheme.
Search requires at least two resource characters, exact scheme/netloc Referer,
no `Sec-Fetch-Site: cross-site`, and a listing path: `/demonstrations`, `/cities`,
`/mielenosoitukset-tanaan`, `/submit`, `/city/<city>` (optionally `/tanaan`),
`/tag/<tag>` or `/organization/<24-hex-id>`. Pride search remains excluded.
Origin/fetch metadata do not add restrictions to map/external events. Bot and
device regexes match Flask, mobile before tablet before desktop, otherwise
`other`. Unlike pageviews, event prefetch headers do **not** suppress counting.

Privacy: `DNT: 1` suppresses every event. Inspection of `config.py` shows
`SITE_ANALYTICS_ENABLED` comes only from `config.yaml`, not MongoDB. Go's
public-status/lockdown reader reads MongoDB `panic`, so it cannot supply this
switch. Set Go environment `SITE_ANALYTICS_ENABLED=true` **only** when the
Flask YAML switch is enabled; unset, false and invalid values disable Go writes.
`deploy/go-api/configure_environment.py` writes it for every deployment when
`config.yaml` does not set `SITE_ANALYTICS_ENABLED` to a false value; a missing key
counts as enabled, exactly as in Flask.
This is a startup setting: restart Go after changing it, and keep both settings
aligned during mixed-version operation and rollback. Never infer enablement
from a browser payload. No secrets, IPs, user agents, cookies or visitor hashes
are stored. The current public locale policy is Finnish-only
(`BABEL.PUBLIC_LOCALES: [fi]`); Go writes `language: fi` without decoding Flask
sessions. Expanding public locales requires revisiting this policy before
cutover, not silently merging language buckets.

Each accepted signal performs one best-effort, one-second MongoDB upsert into
`site_analytics`, using the complete filter `{date, hour, event, language,
device, referrer, resource_id?}` and `{$inc: {count: 1}}`. Date/hour use
Europe/Helsinki, including DST; referrer is `internal` or `direct` after the
host guard. No timestamps, visitor documents, pageview fields or extra
collections are added. Repeated beacons count repeatedly. There is no retry
after an ambiguous write and no index/schema migration. Storage failures are
logged without request data and do not change the acknowledgement.

All processed POSTs, including discarded bodies, disabled analytics, DNT,
bots and write errors, return HTTP 200 `{"ok":true}` plus a newline, JSON
content type, `Cache-Control: no-store`, and no wildcard write CORS.
The existing outer Go lockdown gate still applies (503 on lockdown or a
failed closed gate). Other methods are not claimed by the event middleware.
Flask's optional shared limiter remains Flask-owned; deployments enforcing it
need equivalent edge protection before routing activation.

Apache's existing catch-all sends `/api/*` to Flask; the React host uses
`PUBLIC_API_LOCAL` for its own Go reads, not as a blanket browser API proxy.
**Status: active since 11 November 2026.** `SITE_ANALYTICS_ENABLED=true` is set
in the production Go environment (`/etc/mielenosoitukset-api/environment`;
the previous file is kept as `environment.bak-before-analytics-20261111`). A
cross-check event written by Go had exactly the same fields as Flask's
`demo_search` documents, and the test document was then deleted. The routing
include claims the POST path. The activation steps, kept for reference:

1. Set `SITE_ANALYTICS_ENABLED=true` in the Go API service environment on the
   production host (matching Flask's `config.yaml`), and restart it.
2. Cross-check: send the same few events to Flask and Go in a scratch database
   and compare the resulting `site_analytics` documents field by field.
3. Add exactly this rule to `deploy/apache/react-ssr-routing.conf`, using the
   existing submission upstream `127.0.0.1:8091` and preserved host:

   ```apache
   RewriteCond %{REQUEST_METHOD} "^POST$"
   RewriteRule "^/api/analytics/event$" "http://127.0.0.1:8091/api/analytics/event" [P,L]
   ```

Only a loopback proxy can supply forwarded host/proto for Go's origin check.
GET/HEAD/OPTIONS, trailing or nested paths, pageview and vitals stay with Flask.
Roll back by removing that one rule: the unchanged Flask handler writes the same
counter documents. Do not dual-write or replay beacons.

## Service status: `GET /api/status`

Purpose: public status data for standalone React `GET /status`, without calling
Flask for health checks. Authentication: none. GET and HEAD are read-only;
OPTIONS is supported, writes return 405. Query parameters are ignored and cannot
bypass the cache. The response is HTTP 200 even if the database is unavailable:

```json
{"overall_ok":true,"services":[{"name":"Tietokanta","status":"ok","message":"Yhteys kunnossa"}],"updated_at":"10.11.2026 12:00:00 UTC","latency_ms":0}
```

On failure the service has `status: "err"`, `message: "Ei vastaa"`, and
`overall_ok: false`. `overall_ok` covers only the returned checks. `updated_at`
is the response time in UTC and `latency_ms` is the request's elapsed time,
including any probe/cache wait, as in Flask. No hostnames, connection strings,
exception details or versions are returned. Browser/CDN caching is disabled.

Database operations: one MongoDB ping, no collection reads or writes. Performance:
a one-second probe context, no retries at this layer, and one process-local,
mutex-coalesced result (including failures) for 60 seconds. Concurrent requests,
cookies and arbitrary query strings share that result. No Redis response-cache
dependency. The endpoint bypasses the public lockdown gate and its panic read,
so database/lockdown failure cannot hide the status response.

The former Flask view checked MongoDB `ping`, its configured cache's
`set("_status_ping", True, timeout=5)` (success if it did not raise), and its
initialized S3 client's `list_buckets()`. It showed the three names
`Tietokanta`, `Välimuisti`, `Tiedostovarasto`; success messages `Yhteys kunnossa`
or `Saavutettavissa`; failure `Ei vastaa`; overall state, UTC response timestamp
and request latency. Its checks were cached for 60 seconds. Go retains the
database probe, overall state and timing fields.

### Optional cache and file storage rows (off by default)

Go can now own the two checks Flask had, with its own clients
(`go-api/status_checks.go`). Both are off unless their settings are in the Go
service environment, and nothing in `deploy/` sets them yet:

| Row | Setting | Probe |
| --- | --- | --- |
| `Välimuisti` | `STATUS_CACHE_REDIS_URL`, for example `redis://127.0.0.1:6379/0` | `SET moso:status-probe:v1 1 EX 5` on the Redis that Flask's cache uses. Flask's own keys are not touched. |
| `Tiedostovarasto` | `STATUS_S3_ENDPOINT`, `STATUS_S3_ACCESS_KEY`, `STATUS_S3_SECRET_KEY`, optional `STATUS_S3_REGION` (default `us-east-1`, boto3's default) | SigV4-signed `GET /` of the endpoint, the request boto3's `list_buckets()` makes. Any 2xx is reachable; redirects are not followed. |

`STATUS_CACHE_REDIS_URL` must point at Flask's cache Redis (`REDIS_HOST`,
`REDIS_PORT`, `REDIS_DB` in `config.yaml`), never at `PUBLIC_REDIS_URL`: the Go
response cache is a different dependency. Leave it unset if production Flask
uses `CACHE_TYPE: SimpleCache`, which keeps its cache in process and has nothing
for Go to reach. The S3 values are Flask's `S3.ENDPOINT_URI`, `S3.ACCESS_KEY`
and `S3.SECRET_KEY`; the endpoint must be `https` (plain `http` only on a
loopback host). An incomplete or invalid setting disables only that row, with a
log line, and never stops the API.

The configured rows follow `Tietokanta` in the order above, run in parallel
with the database probe, share its one-second deadline and 60-second result,
and use the Flask names and messages. `overall_ok` is false if any row fails.
The React page accepts `[Tietokanta]` with optional `Välimuisti` then
`Tiedostovarasto`, and its note names only the rows that are not checked
(no note when all three are present). Any other shape renders as unavailable.

Activation, when the maintainer decides it: confirm Flask's `CACHE_TYPE` and S3
settings read-only, add the settings to the Go environment, restart Go, check
`/api/status` and get a visual review of `/status` with the new rows. Rollback:
remove the settings and restart; the page returns to the single database row.

Current cache behavior: [public response caching](go-public-cache.md). The
initial-slice and document-cache descriptions below are historical layer
details, not a promise of per-request freshness through Redis or Cloudflare.

Owner direction (29 October 2026): start with freely accessible demonstration
information APIs at api.mielenosoitukset.fi, using Go and the existing MongoDB.
The existing detail page will adopt the API in a later slice. No frontend,
Flask authentication, database schema or write ownership changes in this slice.
The initial server is based on the maintainer's `codex/go-mongodb-demonstrations-api`
working tree, not a parallel implementation.

## Contract before implementation

`GET /api/demonstrations/{identifier}?lang=fi` retrieves one public event. The
identifier accepts the existing public forms in the same precedence as the Flask
detail route: BSON ObjectId, then an alias ObjectId, then a running number, then
a slug. Resolution is capped at 200 characters and rejects anything outside
`[A-Za-z0-9-]` as invalid input. A nonpublic original never resolves through one
of its aliases, so an unpublished duplicate cannot be reached by another ID.
Consumer: the planned React detail page and external clients. No token, cookie,
session or privileged override. All origins may read the API; credentialed CORS
is not enabled. `lang` accepts fi/en/sv; omission uses the document default.
Title, description and tags fall back field by field to original content,
matching `utils/demo_localization.py`. Unknown or duplicate parameters are 400.

The database query uses the existing `_id` index in `demonstrations`. It requires
approved=true and hide/rejected absent or exactly false, mirroring DEMO_FILTER's
visibility rules. Cancelled and past public events remain readable as on the
existing detail page. Hidden, rejected, unapproved and missing events all return
404. There is no administrative bypass. Projection and a separately constructed
response both allowlist fields; never serialize a raw BSON document. Nested
organizer and translation metadata are also allowlisted. Hidden private names,
submitter/contact details, moderation, tokens and unknown fields are never
included. The organizer contact extension below permits only explicitly public
organizer email. No joins or geocoding/writes on a read request.

Response fields: `_id`, `title`, `description`, `tags`, `date`, `start_time`,
`end_time`, `city`, `address`, `route`, `latitude`, `longitude`, `cancelled`,
`slug`, `running_number`, `parent`, `event_type`, `facebook`, `img`, `cover_picture`,
`cover_source`, `preview_image`, `gallery_images`, `organizers`, `default_language`,
`resolved_language`, `available_languages`, `likes`, and on the detail endpoint `description_html`. `parent` is the series identifier of a
recurring occurrence, or null; it lets a host link back to the series without a
second Flask request. `likes` is the public attendance total the detail page
already prints; it is null when the stored counter is missing, negative or not a
whole number, so a page never reports zero participants it cannot prove. Aliases are accepted for lookup but never returned. Route is a string array, accepting stored arrays and comma-separated/JSON-array legacy strings. Gallery images also support the old `images` field. Optional textual/numeric values
are null when absent or malformed; arrays are empty instead of null. Coordinates
accept legacy numeric strings. `cover_source` belongs to each returned event,
so changing a recurring occurrence does not reuse another occurrence's image
policy. Descriptions are content, not a trusted HTML rendering instruction.

The detail endpoint (not listings or home cards) also returns `description_html`:
the served `description`, parsed with the HTML5 parser in `golang.org/x/net/html`
(scripting off, like a browser's `DOMParser`) and rebuilt from the detail page's
vocabulary only: `p`, `br`, `ul`, `ol`, `li`, `strong`, `b`, `em`, `i`,
`blockquote`, `h2`-`h4`, `hr`, `code`, `pre` and `a`. Script, style, embedded
content and form controls are dropped with their text; other elements are
unwrapped. No attribute survives except a link's `href`, which must be an http(s)
URL or a site-relative path or fragment and gets `rel="noopener noreferrer"`. The
rules mirror `sanitizeDescription` in `frontend/src/components/detail/content.ts`,
so the React host can render the description on the server and the browser shows
the same markup. It is an empty string when there is no description. It is left
out in two cases, and the detail page then sanitizes the description in the
browser, as it does for responses cached before the field existed:

- its JSON encoding would be longer than 64 KiB. `encoding/json` writes `<`, `>`
  and `&` as six-byte escapes, so that is roughly 18 KiB of markup or more; the
  limit keeps a very long description from pushing the response past the shared
  cache's 256 KiB entry limit;
- the parser refuses the description (for example more than 512 open elements),
  since serving it escaped would show the markup as text.

Treat the field as optional for these reasons.

The rules exist three times: this Go function, the browser's
`sanitizeDescription`, and Flask's `sanitize_stored_html` (which also allows
`mailto:` links and `h1`, `h5`, `h6`). There is no shared test fixture yet; a
change to one needs the same change, or a stated difference, in the others.

The public organizer DTO now contains nullable `name`, `website`, `logo`,
`organization_id` and `email`, plus boolean `is_private`. This extends the
original no-email API contract to support public contacts on the single React
detail view. Email is included only when the stored `show_email_public` value is
exactly boolean true and email is a string. Missing, false, null, numeric, array
or string consent never defaults to true. A computed MongoDB projection removes
unconsented email before decoding; response construction independently enforces
the consent check for raw inputs too. Private organizers without explicit
`show_name_public: true` remain anonymous placeholders: name, website, logo and
organization ID are null. A separately consented public email is the sole
identifying exception for those placeholders. Organization IDs are returned only
for nonprivate entries. No private organizer token, raw contact record or
unknown nested metadata is returned, and there is no organization collection
join or inference of publication consent.

Recurring-parent *content* selection, organization enrichment and personalized
follow/attendance state are intentionally not part of this initial contract.
This is not a drop-in replacement for the authenticated Flask API.

### Suggestion form prefills

The detail endpoint additionally returns `suggestion` for the standalone React
`/suggest_change/<id>` form. Its string fields are `title`, `date`, `start_time`,
`end_time`, `city`, `address`, `facebook`, `tags`, `route`, `organizers` and
`description_markdown`. These use original stored content, not the requested
translation. Tags/routes use comma-space separation (including repeated stops),
organizers use newlines and public name/contact display formatting. Empty values
are empty strings. Markdown conversion mirrors Flask's existing editor using
the installed Go HTML tokenizer, without accepting HTML as trusted UI markup.

Visibility and organizer consent rules above apply unchanged. If redaction makes
the organizer list incomplete, `organizers` is empty and optional
`organizers_current` holds only the safe public display names. This prevents an
untouched form from proposing replacement of a partially redacted list. Internal
projection redaction flags are not serialized. No new database read, write,
session scope, or Flask render dependency is introduced. This extension is only
built for detail responses, not for listing or home cards.

Invalid identifier/parameters:400; unknown or nonpublic event:404; identifier
lookup or database failure:503, both with a bounded generic error. Responses are
JSON and nosniff. Successful public responses follow the current shared-cache
policy; moderation is rechecked on origin loads, not on Redis/CDN hits.
GET/HEAD/OPTIONS only; no arbitrary queries, list dumps or write methods.
`GET /health` checks MongoDB connectivity with a short deadline.

## Runtime and verification

Run from `go-api/` with Go1.27.3 and the MongoDB Go driver v2.9.2 (MongoDB4.4+; inspected production version7.0.37):

```
MONGODB_URI=mongodb://127.0.0.1:27017 MONGODB_DATABASE=your_database go run .
go test -race ./...
go vet ./...
```

Both MongoDB settings are required: no guessed production database. API_ADDR
is loopback-only by default (127.0.0.1:8080). The maintainer explicitly authorized reuse of the existing production MongoDB
credentials on29October2026. The API implementation performs reads only, but
the credential itself may allow broader operations; do not claim database-enforced
read-only access. A separately scoped principal can be introduced later. One MongoDB
client/pool per process, bounded pool and request/server deadlines. The API
neither migrates nor creates indexes, users, collections or background jobs.
Never put MongoDB credentials in Git, logs or browser code.

Production DNS/TLS/proxy/service configuration must be verified before public
publication. Existing Apache/Gunicorn serves Flask; the checked-in Caddyfile is
development-only. Rollback: stop the independent Go service and remove its API
vhost; existing website and Flask API remain operational. No page switches to
this API in this slice.

Use the existing `scripts/measure_http_latency.py` for p50/p95/p99 with recorded
sample size, environment and errors. A projected JSON read vs full HTML is a
comparison of different workloads, not proof that Go alone accelerated the page.
Record actual measurements before claiming gains; end-to-end page gains remain
unmeasured until integration. Tests must include hidden/rejected/unapproved,
private nested fields, localization, missing/null legacy values, CORS, methods,
timeout/failure and real MongoDB query/projection behavior.


Reproducible isolated comparison (project development services/dependencies):

```
python3.12 scripts/measure_detail_api_latency.py --output-dir /tmp/moso-detail-api-latency --samples 200
```

The script seeds only its own disposable test database, starts the real Flask
fixture and Go service, alternates warm requests and saves percentiles, payload
sizes, cache headers and source hashes. It overrides the historical fixture
cleanup to drop only its own database. Do not present HTML-vs-JSON results as a
Go-only gain or page-rendering improvement. The frontend has not switched yet.

Production setup is documented in deploy/go-api/README.md. Publication requires
verified TLS/vhost/service and public health/data checks. Credentials are reused
only inside the server with a root-owned0600 environment file. No database
data write or existing website routing is changed by API publication.
The local default port8080 is already occupied on the inspected production host;
choose a verified unused loopback port in deployment, not the default blindly.


## Demonstration detail cache

The process-local document cache is keyed by ObjectId, with memoized JSON per
language. Defaults are a15minute soft lifetime,24hour hard lifetime,128MiB total
budget across32shards, and256KiB per entry. Background version checks refresh
changed public documents; identical misses are coalesced and database concurrency
is bounded. Definitive missing/nonpublic results have a short negative cache;
transient database errors are not negatively cached.

The document-cache handler resolves identifiers and checks public visibility
before loading a body. The outer Redis/CDN response tier can answer without
running that handler, so edits and moderation changes may remain visible until
response freshness expires. See the cache guide for the tier-by-tier policy.
Errors, `no-store` paths and `/health` stay uncached. The Apache
vhost must not set `Cache-Control` itself: `Header always` writes
`err_headers_out`, which Apache merges into the proxied response, so a `no-store`
there ships beside the API's policy and disables browser and edge caching. A
Cloudflare Cache Rule is still required before the edge caches these JSON reads;
without one they report `cf-cache-status: DYNAMIC`. No MongoDB schema/index
change is required. Redis uses the existing local service with an isolated
bounded namespace; activation and rollback are described in the cache guide.

## Recurring series endpoint

`GET /api/series/{parent}?lang=fi` returns one public recurring series and its
bounded occurrence list, replacing the reads the Flask chooser page performs.
`parent` is the `recu_demos` ObjectId; anything else is 404, because a series
parent is never reachable by slug, running number or alias. The parent must be
approved with `hide` and `rejected` absent or exactly false, otherwise the
answer is 404: there is no privileged override and no session is read.

The occurrence query mirrors the existing page: children whose `parent` is the
ObjectId or its string form and that are publicly visible, split into upcoming
(today through +90 days), past (before today) and cancelled (within ±90 days),
each capped at 16 documents, merged by id and sorted by date, start time and id.
Only raw fields are returned; selection, display order and the index window are
the caller's decisions.

```json
{"id": "66fa...", "occurrences": [{"id": "66fa...", "slug": "may-day-2026",
  "running_number": 4242, "date": "2026-12-01", "start_time": "14:00",
  "end_time": "15:00", "cancelled": false}]}
```

The endpoint is read-only and needs no cookie. Its database loader has no
document cache; the outer Redis/CDN response tier now caches series for five minutes.
One parent read plus three indexed range queries serve a request; there is no
aggregation and no collection scan.

## Related demonstrations endpoint

`GET /api/demonstrations/{id}/related?lang=fi` lists the demonstrations an admin
linked to this one as practically the same event ("Liittyy mielenosoitukseen").
`id` takes the same identifiers as the detail endpoint. The link is a symmetric
list of ObjectIds in `related_demos` on both documents, written only by the Flask
admin (command center), so the Go API never writes it. Titles, dates and cities are
read here at request time, never copied, so a renamed or rescheduled target cannot
show stale text. Only publicly visible targets (the shared visibility rule, and not
taken down) come back, at most 10, sorted by date; an unlinked or fully private
set is `{"related": []}`. The answer carries `Cache-Control: public, max-age=60`
and is outside the Redis tier, so a new link shows within a minute.

```json
{"id": "66fa...", "related": [{"id": "6b16...", "title": "Ilmastomarssi",
  "date": "2026-12-05", "start_time": "14:00", "city": "Helsinki",
  "slug": "ilmastomarssi", "parent": "66fe...", "cancelled": false}]}
```

## Detail identifier compatibility

Production now carries non-unique, sparse `aliases_1` and `running_number_1`
indexes on `demonstrations`, alongside the existing `slug_1`. Verified on the
live database with `explain`: slug, running number and alias lookups each take
an `IXSCAN` with one document examined (zero for a miss), so resolution does not
scan the collection. These indexes were approved and created separately from the
code change; a deployment that skips them still works but resolves slugs,
running numbers and aliases by collection scan.


Public ObjectIds resolve in one indexed `_id` read. A miss checks whether a
nonpublic original exists before permitting alias fallback; numeric identifiers
try `running_number` before `slug`. Lookups project only `_id` and share the
existing three-second deadline, but a one-document result limit does not bound
how many records MongoDB must examine. Resolution is not cached inside the
document loader; Redis/CDN can reuse a response until its policy expires. Existing public slug URLs
can therefore resolve without a Flask hop.

The cached detail handler performs the same resolution before its cache lookup
and keys the cache by the resolved ObjectId. Two URLs for one event share a
cached document. Redis/CDN responses may delay renamed slugs or moderation
changes until their response TTL expires. Invalid identifiers are rejected
before any query; unknown and nonpublic identifiers return 404 with the
not-found cache header.

### Identifier index rollout requirement

A read-only production check on 1 November 2026 found approximately 61,267
demonstrations, an existing `slug_1` index, and no identifier indexes on `aliases`
or `running_number`. `explain` with `queryPlanner` showed exact slug bounds for
slug lookup. Alias/running-number lookup instead used the approved-event index
with broad date/cancelled bounds and post-fetch filtering. This was a plan
inspection only: no full scans were executed and no latency claim is made.

Non-unique sparse indexes approved and created in production on 1 November 2026:

```javascript
db.demonstrations.createIndexes([
  { key: { aliases: 1 }, name: "aliases_1", sparse: true },
  { key: { running_number: 1 }, name: "running_number_1", sparse: true }
]);
```

These do not impose uniqueness or rewrite stored events. Sparse indexes omit
documents lacking the identifier; array aliases use MongoDB's multikey index.
The post-creation `queryPlanner` check confirmed identifier equality bounds on
`aliases_1` and `running_number_1`. This did not execute a full collection scan
or establish a latency improvement. Removing just these named indexes reverses the index addition if needed;
review other consumers before doing so.

## Portable home-page data

The React home page can read `GET /api/home?lang=fi` directly, without a Flask
content request. `lang` accepts fi/en/sv and defaults to fi. Unknown, duplicate
or unsupported parameters return 400. This public read needs no session/token;
CORS is uncredentialed and the normal GET/HEAD/OPTIONS and nosniff policy
applies. The in-process cache starts refreshing after60seconds. The outer
runtime Redis/CDN policy is five minutes, with60seconds for browsers; see
[the cache guide](go-public-cache.md). No personalized attendance or
privileged override is provided.

Response: `{ "events": [...], "recommended": true|false }`. Each card contains
only `_id`, `title`, `date`, `date_display`, `start_time_display`,
`end_time_display`, `city`, `address`, `tags`, `cover_image`, `cancelled` and
`detail_url`. Title/tags use the existing supported-language field fallback.
Missing covers are empty strings. URLs use `/demonstration/<ObjectId>`, except
an occurrence of a public series, which links straight to its series page
`/demonstration/<parent>/children?occurrence=<slug or id>` (the target the
detail route would redirect to; one batched `recu_demos` read per page, see
`series_links.go`). Listing cards follow the same rule.
No descriptions, organizer/contact records, translations object, accounts or
moderation fields cross the projection/response boundary.

Selection reads at most 50 recommendation references, ordered by
`recommend_till` and `_id`, then their matching future approved public events.
Invalid reference IDs are skipped. Recommended events retain their
recommendation order, with event date as fallback. If none remain, read the
first six future public events sorted by date and `_id`. Dates use
Europe/Helsinki. Events require scalar ObjectIds/ISO date strings,
approved exactly true, hidden/rejected absent or exactly false, and not
cancelled. Empty results are successful with an empty events array. This
retains the existing home recommendation precedence with an explicit public
payload/result bound, not a general listing/search API.

MongoDB operations are bounded projected reads of `recommended_demos` and
`demonstrations`, using the existing indexes; no schema, new index, authentication
or write changes. A three-second request deadline bounds database work. Failures
return generic 503, with no query/data details. Moderation visibility is checked
when MongoDB is read, not for every HTTP request: response caches reuse the
public payload. See [the shared cache policies](go-public-cache.md) for current
Redis/CDN lifetimes, keys, activation and invalidation limits.

Deploy the Go binary exposing `/api/home` before enabling direct home requests
on the public frontend. Verify health SHA and a public home response, then
release the frontend. Keep the existing source/HTML fallback until that API
release is available; a pure React host uses the same response contract and
public URL paths. Roll back via the existing atomic Go release switch and
frontend source revert. Endpoint implementation alone is not a production
deployment or evidence of improved response latency.

### Card picture copies: `cover_variants`

Home cards and listing cards (`GET /api/demonstrations`) may carry one more
field, `cover_variants`, when smaller copies of the card picture exist:

```json
{
  "width": 2000,
  "height": 900,
  "webp": [{"url": "https://<cdn>/DEM/v1/demo_pics-7/w400.webp", "w": 400}],
  "jpeg": {"url": "https://<cdn>/DEM/v1/demo_pics-7/w800.jpg", "w": 800}
}
```

`width` and `height` are the original picture's, upright. `webp` lists one
entry for each stored width, in the record's order (the job writes them
narrowest first); `jpeg` is a single fallback copy.
The field is left out, and the card keeps only `cover_image`, unless all of
these hold (`go-api/card_variants.go`):

- `cover_image` is a CDN original, `https://<cdn>/DEM/<type>-<N>.jpg`, with no
  query or fragment;
- its `media_variants` record is `done` for version 1 and records exactly
  that `cover_image` address;
- every copy key is `DEM/v1/<type>-<N>/w<width>.<webp|jpg>` for this record's
  own `<type>-<N>`, with the width and format the record states, and there is
  at least one WebP copy and the JPEG copy.

A failed `media_variants` read leaves every card without the field; the
listing and home responses still succeed. Clients must treat the field as
optional and fall back to `cover_image` when a copy does not load. How the
copies are built, and how to take one picture's copies down, is in
[the image variants design](performance/velocity/image-variants-design.md).

## Upcoming-event horizon

Open-ended "upcoming" reads stop two years ahead (`upcomingHorizonDays` in
`go-api/series.go`): the listing (`GET /api/demonstrations` without `date_end`
or `max_days_till`), the home batch and the city event counts. An explicit
`date_end`, a start/end range or `max_days_till` is used as given. The bound
exists because recurring series once generated occurrences up to the year 3100
(#1029); it also keeps listing totals and pagination meaningful.

## Suggestion forms: `POST /organization/<id>/save_suggestion` and `POST /suggest_change/<demo_id>`

Step 2 of the write migration (see `docs/go-write-api-proposal.md`, sections 2 and 3).
Go handlers exist but ship **dark**: they answer only when the Go environment has
`SUGGESTIONS_GO_ENABLED=true` and public submissions are configured
(`PUBLIC_SUBMIT_ORIGIN`, `PUBLIC_SUBMIT_SECRET`). Unset, any other value or a
missing origin means the requests fall through unchanged. Apache does not route to
them.

What Go does, matching Flask:

- Same stored documents. Organisation: `org_edit_suggestions` (fields, `meta`
  with IP, user agent and the untrimmed form email, pending status, `created`
  audit entry) and a `cases` row of type `organization_edit_suggestion`
  (running number = highest + 1, from 100001; top-level `organization_id` stays
  null; the reporter's account id is read through the existing read-only
  `/api/session` call, as for `/api/submissions`). Demonstration: `demo_suggestions`
  with the string `demo_id` spelling kept, only changed fields, raw
  `original_values`. No new schema, index, session or auth change.
- Same normalisation: tags, route (including Python-literal lists), organizer
  text, "same clock time" comparison, HTML-to-Markdown comparison of the
  description and a port of the Python-Markdown (`sane_lists`, `nl2br`) plus
  allowlist pipeline.
- Moderator mail: Go inserts the finished HTML into `email_queue` in the existing
  job shape (`status: pending`, null sender, recipient `tuki@mielenosoitukset.fi`).
  Flask's worker sends it. Go never sends mail. Like Flask's non-strict
  `queue_email`, an insert failure is logged and the visitor still sees success.
- Same redirect targets, plus a notice flag because Go cannot set Flask's flash
  cookie: 302 to `/organization/<id>?suggestion=saved` or
  `/demonstration/<id>?suggestion=sent`; missing target and bad demonstration id to
  `/`; an unchanged form with no comment, a failed save and an over-long
  description back to `/suggest_change/<id>?suggestion=empty|failed|too_long`.
  The React pages (`suggestion-notice.tsx`) turn the flag into the message Flask
  flashes. A malformed organisation id is a plain 400 (Flask returned a 500).
- Limits: Flask's shared defaults (10 per second, 3600 per hour per client, using
  the existing Go rate buckets), the 500,000 byte form size Werkzeug enforces, the
  outer lockdown gate and a panic check. Added for safety, not in Flask: a
  same-origin check (`Origin` must match when sent, `Sec-Fetch-Site: cross-site`
  refused) and a 50,000 byte cap on `description_markdown`.

Known gaps (see the pull request for the open questions):

1. Flask's flash message cannot be set by Go. The React notice above replaces it
   (shipped with the follow-up pull request; it needs the visual reviewer SHIP).
2. Case numbers are allocated read-then-write in both Flask and Go, so two
   writers can pick the same number. Unchanged from Flask; a shared atomic
   allocator needs a separate approval.
3. The Markdown port matches Python-Markdown on the fixture corpus and on a seeded
   differential corpus of 1,500 random inputs (regenerated with the fixture);
   cases outside those are untested. Output is
   always escaped and allowlisted.

Parity is checked by `tests/test_go_suggestion_parity.py`, which runs the real Flask
handlers and writes `go-api/testdata/suggestion_parity.json`; the Go tests
(`suggestion_parity_test.go`, `suggestion_write_test.go`) replay it. After changing
the Flask side run `UPDATE_GO_FIXTURES=1 python -m pytest tests/test_go_suggestion_parity.py`
and update the Go port until `go test` passes. The store test against a real
MongoDB runs when `REMINDER_TEST_MONGO` is set.

### Activation (needs the maintainer's go)

Done by pull request on 20 November 2026 with the maintainer's go: `configure_environment.py` writes
`SUGGESTIONS_GO_ENABLED=true` whenever public submissions are on (`SUGGESTIONS_GO: false` in
`config.yaml` opts out), the two POST rules are live in `react-ssr-routing.conf`, and
`release_routing.sh` refuses the include unless a cross-site POST to the Go route answers 403
(so a missing flag keeps Flask in charge). The React notice (gap 1) shipped earlier. The manual
steps below are kept for reference.


1. Set `SUGGESTIONS_GO_ENABLED=true` in `/etc/mielenosoitukset-api/environment` and restart
   the Go service. Public submissions must already be configured.
2. Ship the React notice (gap 1) first.
3. Add to `deploy/apache/react-ssr-routing.conf`, using the submission upstream:

   ```apache
   RewriteCond %{REQUEST_METHOD} "^POST$"
   RewriteRule "^/organization/[a-fA-F0-9]{24}/save_suggestion$" "http://127.0.0.1:8091%{REQUEST_URI}" [P,L]
   RewriteCond %{REQUEST_METHOD} "^POST$"
   RewriteRule "^/suggest_change/[a-fA-F0-9]{24}$" "http://127.0.0.1:8091%{REQUEST_URI}" [P,L]
   ```

4. Cross-check on a scratch database, then submit one of each and confirm the
   documents, the case and one queued mail.

**Revert:** remove the two rules and, optionally, unset the variable and restart.
Flask's handlers are unchanged and write the same documents. Saved suggestions,
cases and queued mail stay readable; nothing needs replaying.
