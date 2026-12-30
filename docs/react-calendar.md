# React calendars

## Year and city extension contract

The host also owns GET/HEAD `/calendar/<year>/` and
`/city/<city>/calendar/`, `/city/<city>/calendar/<year>/`, and
`/city/<city>/calendar/<year>/<month>/`. City keys come from the existing
municipality catalog. A shared city selector preserves the selected year/month
and uses ordinary navigation; its GET form also works without JavaScript.

`GET /api/calendar/<year>` returns the same public count summary with `month: 0`
and at most 366 populated dates. Both year and month endpoints accept one literal
`city` catalog key/name. The response echoes its canonical `city` key when scoped;
unknown cities/duplicate or unrelated parameters are 400. MongoDB restricts the
date interval to the selected year or month and reuses the listing API's city
matching, including stored city keys. No write/auth/schema changes. One annual
aggregation replaces twelve monthly API requests. Scoped cache keys include the
canonical city and year/month; national and city responses never share an entry.

The standalone host owns GET/HEAD `/calendar/` and
`/calendar/<year>/<month>/`. Explicit month URLs, previous/next month links and
the year-view link keep normal document navigation. Day selection and pagination
use `?day=9&page=2#calendar-agenda`, preserving Back/Forward and reload behavior.
The annual view reuses the same seven-column grid, with twelve month panels.
Years 2000–2100 and months 1–12 are accepted; invalid months return 404.
The default month and today's indicator use Europe/Helsinki. Existing legacy
calendar layout cookies do not select a second layout in the React screen.

## Public API contract

`GET /api/calendar/<year>/<month>` returns
`{year, month, total, days: [{date: "2026-11-09", count: 2}]}`.
Only nonempty days appear, sorted by ISO date, with at most 31 rows.
There is no authentication, privileged override or private field projection.
Invalid month/query values return 400; unavailable database returns 503 with
no-store. Optional `lang=fi|en|sv` is validated but does not change numeric counts.

MongoDB applies the shared public visibility/type predicate, excludes cancelled
events, bounds `date` to the selected month, groups by date and returns counts
only. Invalid calendar dates are discarded. It neither loads every event into
Python nor retrieves event bodies. No new indexes, collections or writes.
Selected-day cards use the existing public listing endpoint with exact start/end
date, `in_past=true`, language and pages of 20. This includes past public events
without truncating a busy month. Images/attendance use the shared card component.

## Caching and failure behavior

The summary has a bounded 64-period, one-minute in-process cache, four concurrent
database reads, singleflight per normalized month and a three-second deadline.
Redis uses the existing source-scoped response cache with a versioned month key;
shared/CDN freshness is five minutes, browser freshness one minute. ETag, Age,
HEAD and 304 use the existing public response layer. Failed reads are not cached.
Moderation changes can take the existing cache windows to appear (up to one
additional minute if a shared miss reuses a warm process entry).
The host caches successful summaries for one minute (64 entries, eight pending
keys, 1.5-second API deadline). It inlines the summary into the document so the
browser paints the grid without another summary request. Day lists use existing
listing caches and are fetched only for the selected nonempty day.
Private header sessions and page HTML are never shared-cache entries.

The head includes a Finnish month title, description, canonical explicit month
URL and CollectionPage metadata. Query variants are noindex/follow. No-JS output
lists populated dates linking to selected-day calendar URLs. An explicit day
URL reads one cached Go listing batch and renders actual event-detail links and
pagination in the no-JavaScript fallback. React reuses that inlined batch without
another browser fetch. This preserves discovery without new Flask markup.

The month view (`/calendar/<year>/<month>/` and its city variants, not the year
view) is server-rendered: the host renders `CalendarScreen` with
`renderToString` and the client hydrates it, so the grid and the selected day's
cards are in the first response and a day link's `#calendar-agenda` scroll lands
on the final layout. For the plain month URL the selected day's batch is
optional: for the current month the host reads today's batch alongside the
summary, for other months after it, and waits at most 250 ms. A slow or failed
optional read leaves the day to the browser, as before, and the page still
answers 200. A failed read for an explicit `?day=` URL is still a 503, and the
host then sends no server markup; the client hydrates only when the bootstrap
has a summary and no failed day read, the same test the server uses. The "today
is" line reads the clock during render and carries `suppressHydrationWarning`,
since it can differ across midnight. The screen scrolls to the agenda and
focuses its heading after the window `load` event, not on hydration: the
server-rendered page can hydrate before the asynchronously loaded `style.css`
makes `<body>` the scroll container, and a scroll made before that is lost
(about one load in ten in the lab). The rendered month works without
JavaScript (its day, month and page controls are links), so a server-rendered
month sends no `<noscript>` fallback copy; the fallback stays for the year view
and for a 503. Global pageview/Matomo
tracking uses the existing standalone application path.

## Rollout

Build with `npm run app:build` and `npm run build`, run the public-host verifier
and focused Go/Mongo tests, and complete independent visual acceptance. The
reviewed Apache include claims calendar GET/HEADs, including year and city
views, never writes. After approved deployment, activate with the documented
`deploy/release_routing.sh <release-sha>` flow. The month release (#1033) is already
active; activate the expanded include immediately after the year/city release
passes its health checks, so its newly visible city links reach the React host.
Its backups and configtest support routing rollback. For the year/city extension,
restore both the previous include and the previous React host release (see
`docs/react-ssr-app.md`) so the host also stops offering the new city URLs.
The Go reads remain backwards compatible; there are no data changes to undo.
This PR alone does not activate production routing.
