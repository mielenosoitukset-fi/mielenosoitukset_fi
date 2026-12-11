# Competitor benchmark: Finnish event and demonstration listings

Owner: VELOCITY competitor lane. Measured 2026-12-11 (field data) and
<!--LAB_WINDOW--> (lab). Times are Helsinki time (EET).

This compares mielenosoitukset.fi with other Finnish services where people look
up upcoming public events. It keeps field data (real Chrome users, from the
Chrome UX Report) and lab data (scripted page loads from one machine) apart, and
it makes no claim about Finland as a whole: every ranking below holds only for
the sites, pages, dates and conditions listed here.

## Summary

<!--SUMMARY-->

## 1. Selection

### Inclusion criteria

A service is included when all of these hold:

1. Its interface is in Finnish and aimed at people in Finland.
2. It lists upcoming events that the public can attend.
3. Each event has its own detail page.
4. The list can be filtered by location, and the filtered list is an ordinary
   page load (a URL), so it can be measured without filling in a form.
5. It can be used without an account and without accepting terms or cookies.
6. It serves an automated browser that identifies itself (checked during
   selection with the mission harness's user agent, which ended in
   `moso-velocity-bench/1`; the lab run used the same string ending in
   `moso-velocity-lab/velocity-competitors`). Bot protection is never
   bypassed, and CAPTCHAs and challenges are never solved.

Keyword search is measured where it is URL-addressable, but it is not an
inclusion criterion. When several candidates run on the same software platform,
one represents the platform: the one where every journey step was verified to
work. This keeps one platform from filling the sample.

### Candidates considered

Candidates came from web searches (Finnish queries for demonstration lists,
event calendars and event search), known city and organisation calendars and
ticketing sites. Each was checked with at most a few ordinary page visits on
2026-12-11.

| Candidate | Kind | Decision | Reason |
| --- | --- | --- | --- |
| mielenosoitukset.fi | demonstration listings | measured | This project. |
| tapahtumat.hel.fi | City of Helsinki event calendar | **included** | Meets all criteria. Location filter is by venue (no district parameter). Keyword search is not URL-addressable (`text`, `q` and `search` parameters are ignored), so its search step is not measured. |
| kalenteri.turku.fi | City of Turku event calendar | **included** | Meets all criteria; every journey step verified. Represents its platform (below). |
| tapahtumat.tampere.fi | City of Tampere event calendar | represented by Turku | Same platform as Turku; its keyword search could not be shown to filter results. |
| tapahtumat.vantaa.fi (from vantaa.fi) | City of Vantaa event calendar | represented by Turku | Same platform. |
| tapahtumat.munoulu.fi (from ouka.fi) | City of Oulu event calendar | represented by Turku | Same platform. |
| menoinfo.fi and regional Menoinfo calendars | newspaper event network | excluded | The front page only links to regional calendars on the Turku platform; the Uusimaa and Pirkanmaa calendars answered HTTP 503 to both a browser and plain HTTP requests on 2026-12-11. |
| vasemmisto.fi/tulevat-tapahtumat | political organisation calendar | **included** | Meets all criteria; closest in content (demonstrations, market-square events). No keyword search, so its search step is not measured. Detail pages live on local subdomains (helsinki.vasemmisto.fi). |
| ticketmaster.fi | ticketing and event listing | **included**, detail not measurable | Meets the criteria for its lists, city filter (`/discover/helsinki`) and search. Its event pages answer HTTP 403 with an empty page to the identified automated browser (checked on two events), so the detail step is not measured. It blocks the plain headless browser token too, but serves the harness user agent. |
| lippu.fi | ticketing | excluded | Refuses automated browsers: every load ends in `net::ERR_HTTP2_PROTOCOL_ERROR`; PageSpeed Insights could not fetch it either. |
| tiketti.fi | ticketing | excluded | No location filter and no URL-addressable search found. |
| espoo.fi/fi/tapahtumat-espoossa | City of Espoo event search | excluded | Search and filters run client-side in the URL fragment (Cludo); a location-filtered list could not be reached as a page URL. |
| myhelsinki.fi/fi/tapahtumat | Helsinki tourism events | excluded | No location filter (Helsinki only; category chips are client-side). |
| stadissa.fi | Helsinki event listing | excluded | No location filter (Helsinki only). |
| sak.fi events | trade union confederation | excluded | Location filter is client-side only; most listed events are internal. |
| elokapina.fi | climate movement | excluded | Events are an embedded calendar without event pages, filter or search. |
| eventbrite.fi | ticketing | excluded | English interface even with a Finnish locale. |
| allevents.in/helsinki | event aggregator | excluded | English interface. |
| amnesty.fi | human rights organisation | excluded | No event listing. |
| greenpeace.org/finland | environmental organisation | excluded | No event listing. |
| visitoulu.fi | tourism | excluded | No own event listing; links out. |
| facebook.com/events | social network events | excluded | Requires login. |
| poliisi.fi | police | excluded | Publishes one-off notices (for example Independence Day), no listing. |
| proukraina.fi demonstration page | organisation page | excluded | A static page, mostly out of date. |

No national calendar of demonstrations other than mielenosoitukset.fi was found.

## 2. Field data (Chrome UX Report)

Field data describes real Chrome users over the 28 days from 12 November to
9 December 2026 (the CrUX collection period PageSpeed Insights showed on
2026-12-11). Each site's users differ
(devices, networks, which pages they open), so these numbers say how each
service performs for its own visitors, not how the sites would compare under
identical conditions. That is what the lab section is for.

**Source and method.** The keyless PageSpeed Insights API was the planned
source, but at 13:31 it answered HTTP 429 "Quota exceeded for quota metric
'Queries per day'" (the shared anonymous quota). The CrUX API and CrUX History
API need an API key, and none was created, so **no CrUX History p75 series was
collected**; only CrUX Vis's summary of the history was read (below). Instead
the public PageSpeed Insights page (pagespeed.web.dev) was
opened once per URL between 13:33 and 13:41 and its "Discover what your real
users are experiencing" panel was read with
`scripts/perf/competitors/psi-field-extract.js`. The page shows p75 values
rounded (LCP, FCP and TTFB to 0.1 s), for "This URL" and for the whole origin,
on the Mobile (phone) and Desktop tabs. All 19 candidate URLs, included or not,
are in
[`benchmark-results/competitors/field-crux-2026-12-11.json`](benchmark-results/competitors/field-crux-2026-12-11.json)
with the share of good, needs-improvement and poor page loads.

**What exists and what does not.** Every included origin has origin-level data
on both form factors. URL-level data is missing for
`mielenosoitukset.fi/` and `/demonstrations` on desktop, for
`vasemmisto.fi/tulevat-tapahtumat/` on both form factors, and URL-level INP is
missing for `mielenosoitukset.fi/demonstrations` on phones. Missing data means
too few CrUX samples; it says nothing about speed. lippu.fi has no result
because PageSpeed Insights could not fetch it.

Origin level, p75, phone:

| Origin | LCP | INP | CLS | FCP | TTFB | Core Web Vitals |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| mielenosoitukset.fi | 1.3 s | 80 ms | 0.00 | 1.0 s | 0.4 s | passed |
| tapahtumat.hel.fi | 2.8 s | 151 ms | 0.44 | 2.2 s | 0.6 s | failed (CLS, LCP) |
| kalenteri.turku.fi | 2.5 s | 176 ms | 0.00 | 0.8 s | 0.4 s | passed |
| vasemmisto.fi | 0.8 s | 89 ms | 0.00 | 0.7 s | 0.4 s | passed |
| www.ticketmaster.fi | 1.5 s | 402 ms | 0.01 | 1.3 s | 1.0 s | failed (INP) |

Origin level, p75, desktop:

| Origin | LCP | INP | CLS | FCP | TTFB | Core Web Vitals |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| mielenosoitukset.fi | 1.1 s | 29 ms | 0.18 | 0.9 s | 0.4 s | failed (CLS) |
| tapahtumat.hel.fi | 2.2 s | 77 ms | 0.33 | 1.6 s | 0.5 s | failed (CLS) |
| kalenteri.turku.fi | 2.5 s | 84 ms | 0.96 | 0.6 s | 0.3 s | failed (CLS) |
| vasemmisto.fi | 0.6 s | 44 ms | 0.00 | 0.5 s | 0.3 s | passed |
| www.ticketmaster.fi | 2.2 s | 188 ms | 0.04 | 1.1 s | 0.9 s | passed |

URL level, p75, for the pages the lab journeys also open (phone / desktop):

| URL | LCP | INP | CLS | TTFB |
| --- | ---: | ---: | ---: | ---: |
| mielenosoitukset.fi/ | 1.2 s / n/a | 79 ms / n/a | 0.00 / n/a | 0.4 s / n/a |
| mielenosoitukset.fi/demonstrations | 1.3 s / n/a | n/a / n/a | 0.14 / n/a | 0.4 s / n/a |
| tapahtumat.hel.fi/fi | 2.7 s / 2.0 s | 207 ms / 116 ms | 0.67 / 0.33 | 0.5 s / 0.4 s |
| kalenteri.turku.fi/fi-FI | 3.5 s / 3.3 s | 221 ms / 111 ms | 0.00 / 0.96 | 0.5 s / 0.4 s |
| vasemmisto.fi/tulevat-tapahtumat/ | n/a / n/a | n/a / n/a | n/a / n/a | n/a / n/a |
| www.ticketmaster.fi/ | 1.4 s / 1.2 s | 324 ms / 153 ms | 0.00 / 0.02 | 0.7 s / 0.7 s |

History, origin level (CrUX Vis, Google's public viewer of the CrUX History
API, read 2026-12-11 14:10-14:15). The words are CrUX Vis's own labels: the
status in the latest weekly 28-day period (2026-11-08 to 2026-12-05) and the
trend since the first period it shows (2026-02-08 to 2026-03-07). The p75
series behind them were not extracted, so this says direction, not size.

| Origin | Phone LCP | Phone INP | Phone CLS | Desktop LCP | Desktop INP | Desktop CLS |
| --- | --- | --- | --- | --- | --- | --- |
| mielenosoitukset.fi | good, improving | good, improving | good, stable | good, stable | good, improving | needs improvement, improving |
| tapahtumat.hel.fi | needs improvement, regressing | good, stable | poor, improving | good, regressing | good, stable | poor, improving |
| kalenteri.turku.fi | good, improving | good, improving | good, stable | needs improvement, stable | good, improving | poor, stable |
| vasemmisto.fi | good, regressing | good, regressing | good, stable | good, regressing | good, regressing | good, stable |
| www.ticketmaster.fi | good, stable | needs improvement, regressing | good, stable | good, stable | good, stable | good, stable |

CrUX Vis also showed that 83.3% of Chrome page loads to mielenosoitukset.fi in
the latest period came from phones, so the phone rows describe most of its
visitors.

**Reading the field data.**

- On phones, mielenosoitukset.fi has the lowest origin INP of the five (80 ms)
  and the second-lowest LCP (1.3 s, after vasemmisto.fi at 0.8 s). It is not
  the fastest origin in this sample on LCP, FCP or TTFB.
- On desktop, mielenosoitukset.fi fails Core Web Vitals on CLS (0.18), as do
  the Helsinki and Turku calendars; vasemmisto.fi and ticketmaster.fi pass.
  CrUX Vis rates mielenosoitukset.fi's desktop CLS as improving since March.
- Since March, CrUX Vis rates no metric as regressing on either form factor
  for two of the five origins, mielenosoitukset.fi and kalenteri.turku.fi; the
  other three each have at least one regressing metric.
- The origins are not like for like. vasemmisto.fi is a whole organisation
  website (mostly articles), ticketmaster.fi includes the ticket shop, and the
  city calendars and mielenosoitukset.fi are event services only.
- At times of heavy traffic, first-time visitors to `mielenosoitukset.fi/` get
  a Cloudflare challenge page before the home page (see 3.1); one such window
  began at 13:17:24 on 2026-12-11. CrUX may count the challenge page
  as the navigation, and the site's own RUM only sees the page after it, so
  neither shows the full wait for the home page in those windows.

## 3. Lab benchmark

### 3.1 Conditions

Every site was measured with the same browser, machine, network emulation and
order, in one sitting.

- **Machine and place:** a local lab machine in Helsinki on its usual
  connection. The network path from Helsinki to each site's servers is part of
  the result.
- **Shared machine:** other work ran on the same machine. Every browser job of the
  mission takes the same lock (`/tmp/moso-velocity-bench.lock`) through the
  mission's first-come-first-served queue (`velocity-lab-run`, which also stops
  a job that runs past its declared limit), so no two browser benchmarks ran
  at once. The first chunks of this run took the lock with a plain `lockf`,
  before the queue existed.
  The run was split into chunks of about 3 to 9 minutes, each its own
  production test window. One turn in the queue (at most 45 minutes) ran up
  to ten chunks back to back (five in the first turns), starting a chunk only while 16 minutes of the
  turn remained. Work
  that does not take the lock (builds, other sessions) still loaded the
  machine, so under the mission's rule a chunk whose samples ran on a busy
  machine (busier than the mission's threshold) is
  provisional: on a busy machine the 4x-slowed mobile renderer may not get a
  full core. A provisional chunk's
  samples are kept apart, in `<base>.provisional.samples.ndjson`, and are not
  in any table. After every chunk had been taken once, each provisional chunk
  was taken again on the same machine at most once, starting only while the machine
  was below the threshold and outside the night stop (the driver waited for
  that, into the next day if need be). Chunks still provisional after their
  retake stay provisional and are listed in section 3.4. Only chunks below the threshold count. The warm-up run is not taken
  again, as its samples are left out anyway. The runner records the host load
  with every sample and a short CPU index with every chunk; those machine
  figures stay in the mission's private records, and the published files say
  only whether a chunk counted or was provisional.
- **Browser:** Playwright 1.58.0 with its Chromium 145 headless build, the
  web-vitals 6.2.2 attribution build that the site's own RUM uses, injected
  before any page script.
- **Profiles** (from [benchmark-protocol.md](benchmark-protocol.md), values
  identical to the mission harness's `bench.config.json` draft of 2026-12-11,
  SHA-256 `6b50abe6…`):
  - mobile: 4x CPU slowdown, 150 ms added latency, 1.6 Mbit/s down,
    750 kbit/s up, 390x844 viewport at 3x, touch, Android user agent;
  - desktop: no CPU slowdown, 40 ms added latency, 10 Mbit/s, 1440x900.
  Throttling is the DevTools protocol's request-level emulation, not
  packet-level: added latency is applied per request, so TCP and TLS round
  trips are under-represented, and TTFB excludes the added latency (it shows in
  FCP and LCP).
- **User agent:** the harness's mobile or desktop Chrome string with the
  mission's marker for authorised test traffic, `moso-velocity-lab/velocity-competitors`,
  at the end, on every site, so each site can see a benchmark is visiting.
  `navigator.webdriver` stays true.
- **Cache:** *cold* is the first navigation in a fresh browser context. *warm*
  is a second navigation to the same URL in the same context, made after the
  other sites' cold loads of that step; in between, the tab shows a blank page
  so it uses no CPU while other sites load.
- **Consent:** nothing is clicked before the cold measurement. After it, if the
  page shows a button whose whole text is a "decline non-essential" choice
  ("Hylkää kaikki", "Kiellä", "Vain välttämättömät evästeet", "Hyväksy vain
  välttämättömät evästeet" and similar), it is clicked, so the warm visit is a
  returning visitor who declined. Nothing is ever accepted.
- **Observation window:** until the load event, then network idle (500 ms
  without requests, at most 15 s), then 3 s more; at most 45 s per load.
- **Beacons:** requests matching `*/api/analytics/*`,
  `*static.cloudflareinsights.com/*` and `*/cdn-cgi/rum*` are blocked on every
  site, as in the harness, so lab runs do not enter mielenosoitukset.fi's own
  statistics. They cover every beacon the site sends (`/api/analytics/event`,
  `/pageview`, `/vitals` and `/track_view`, checked in its source on
  2026-12-11); the site registers no service worker. The patterns are the harness's, so they block mielenosoitukset.fi's
  first-party analytics and Cloudflare Web Analytics on any site, but not other
  analytics such as Google Analytics. The other sites' analytics load as they
  would for a visitor who has not yet answered (cold) or has declined (warm),
  and count in their transfer and request totals. This asymmetry slightly
  favours mielenosoitukset.fi in transfer and request counts, by its analytics
  calls only.
- **Runs and order:** 16 runs for every site, step, profile and cache state.
  As in the mission harness, the first run of every cell is a warm-up: it is
  measured and kept in the raw file but left out of all statistics, because it
  pays for server-side caches that later runs do not. That leaves 15 counted
  runs per cell.
- **Statistics:** the tables follow the mission harness's rules
  (`scripts/perf/bench.mjs`), applied in `scripts/perf/competitors/analysis.mjs`.
  A failed load, a load the site blocked, and an invalid load (a status other
  than 2xx, a Cloudflare `cf-mitigated` answer, a challenge page title, or a
  load that ended on another host) are left out and counted. Percentiles are
  nearest rank. A difference is the median of one site minus the median of
  the other (the average of the two middle values when n is even), with a
  percentile bootstrap 95% interval (10,000 resamples of each side
  independently, seed 20261211). Two sites are compared only when both have
  the same number of usable samples and that number is at least 15; otherwise
  the table gives the reason and no difference, because failed loads are
  rarely random and a site that loses its slow loads would look faster.
- **Chunks:** each run is five locked chunks: mobile home and list; mobile detail
  and location; mobile search; desktop home, list and detail; desktop
  location and search. Within a chunk, for each
  step, every site gets its cold load in turn, starting from a different site
  each run, and then every site its warm load in the same order, so drift over
  the hours of the run spreads evenly across sites. A chunk is all or nothing:
  if it is paused, none of its samples are kept and it is run again.
- **Production protocol:** mielenosoitukset.fi was loaded only under the
  mission's production testing protocol, enforced in
  `scripts/perf/competitors/prod-guard.mjs`. Production requests were made
  only while the shared production gate was open (it is closed while the
  site challenges visitors and when production health is in doubt), never between 22:00 and 10:00 Helsinki time (a chunk started only
  if its 15-minute planned end plus two minutes for a last page load still
  fell before 22:00), and within a request budget for all
  `*.mielenosoitukset.fi` hosts that the private gate sets and that is shared
  with the mission's other test lanes. Every request was counted (subresources
  and service-worker requests included), and a mielenosoitukset.fi page load
  started only when the budget left room for a whole page. The source address was read before each chunk and
  re-checked every minute. Any production response with `cf-mitigated`, HTTP
  403, 429 or 5xx, a failed production load, a document TTFB above 3 s, a
  changed source address or a chunk running past its planned end stops the
  whole run. Every chunk wrote a start and an end record to the mission's
  private test-window ledger, so the site's operators can match the traffic to
  this test. Because of the night closure the run spans more
  than one day; every chunk still measures all sites side by side.
- **Politeness:** ordinary page loads only, never more than one navigation per
  host every 30 s, no forms, no accounts, no search typing: search and
  filter pages are opened by URL. Each site's `robots.txt` was read on
  2026-12-11: none sets a crawl delay and none disallows a journey path
  (kalenteri.turku.fi disallows map, account and legal pages; ticketmaster.fi
  disallows `/search.php`, `/browse` and checkout, not `/search` or
  `/discover`; vasemmisto.fi disallows nothing; tapahtumat.hel.fi has none,
  HTTP 404). mielenosoitukset.fi's own `robots.txt` was behind the same
  challenge as `/`.

**Home page of mielenosoitukset.fi.** From 13:17:24 on 2026-12-11, `/`
answered automated browsers with a Cloudflare challenge page (HTTP 403,
`cf-mitigated: challenge`, "Pieni hetki..."). The challenge was never
completed or bypassed. Lab loads of `/` were made only while the production
gate was open, which is never while the site challenges visitors, and the run stops on
any challenge response, so no challenge page is in the results. Each chunk
records the status of `/` at its start and end.

**Not measurable.** Two steps could not be measured, and neither is counted as
slow:

- `ticketmaster.fi` event pages (detail): HTTP 403 with an empty page.
- tapahtumat.hel.fi and vasemmisto.fi search: no URL-addressable event search.

### 3.2 Journeys

The steps follow what a visitor does: open the front page, find the list of
upcoming events, open one event, filter the list by place, and search. "Essential
information on mobile" is the detail page on the mobile profile, measured as the
time until the event's heading text is visible.

| Step | mielenosoitukset.fi | tapahtumat.hel.fi | kalenteri.turku.fi | vasemmisto.fi | ticketmaster.fi |
| --- | --- | --- | --- | --- | --- |
| home | `/` | `/fi` | `/fi-FI` | `/` | `/` |
| list | `/demonstrations` | `/fi/haku` | `/fi-FI/search` | `/tulevat-tapahtumat/` | `/discover/concerts` |
| detail | `/demonstration/6b16f8371ccdfcdd7f4d0c2b` (18.12.2026) | `/fi/tapahtumat/helsinki:agptzkcwnu` (31.1.2027) | `/fi-FI/page/6b1152e1200dfc4d42014145` (8.3.2027) | helsinki.vasemmisto.fi `/tapahtumat/tiiminvetajakoulutus-ovelta-ovelle-kampanjointiin-2-2/` (14.1.2027) | not measurable |
| location | `/city/helsinki` | `/fi/haku?places=tprek:7256` (venue) | `/fi-FI/topic/650166858a2afc5d69c7418c?mode=event&count=9` (Turun keskusta) | `/tulevat-tapahtumat/?f-events-municipalities=helsinki` | `/discover/helsinki` |
| search | `/demonstrations?search=ilmasto` | not URL-addressable | `/fi-FI/search?q=ilmasto` | no event search | `/search?q=ilmasto` |

The tapahtumat.hel.fi detail page and the Ticketmaster page that could not be
measured are the same event (Kyiv Classic Ballet: Joutsenlampi, 31.1.2027).

### 3.3 Metrics

- **TTFB, FCP, LCP, CLS:** web-vitals 6.2.2 values at the end of the
  observation window. TTFB excludes the emulated latency (see 3.1).
- **Heading visible** (`essential_ms`, detail pages only): the time of the
  first animation frame in which the event's heading text is in the page and
  laid out visible. Browsers do not run animation frames while rendering is
  blocked, so this approximates when the heading is first painted. It is this
  benchmark's own measure, not a Web Vital.
- **TBT:** the harness's definition: long-task time over 50 ms from FCP to the
  end of the observation window. It is not Lighthouse TBT and only compares
  within this benchmark. INP needs real interactions and is not measured in the
  lab; see the field data for INP.
- **Transfer and requests:** encoded bytes and request count from the DevTools
  protocol, cross-origin included, blocked beacons excluded.

### 3.4 Results

<!--RESULTS-->

### 3.5 Findings

<!--FINDINGS-->

## 4. Limitations

Read every number above with these limits in mind.

- **One machine, one place, two days.** All lab data comes from one local lab machine
  in Helsinki; the run started on 2026-12-11 and, because production testing
  stops overnight, continued the next day (see the run line in 3.4). Visitors elsewhere in Finland, on other networks or
  devices, can see a different order. Each site's distance from Helsinki is
  part of its result.
- **Shared and loaded machine.** Other mission work ran on the same machine. The
  lock kept browser benchmarks apart, but other processes still used the CPU,
  and the mobile profile's 4x CPU slowdown is relative to whatever the host has
  free. Chunks taken on a busy machine are kept out of the tables (see 3.1),
  but timings at moderate load are still slower and noisier for every site in
  that chunk. Interleaving spreads this across sites
  but does not remove it.
- **Emulated network.** The DevTools protocol throttles per request, not per
  packet, so connection set-up is cheaper than on a real slow network, and TTFB
  excludes the added latency. Sites that open many connections to many hosts
  are favoured by this.
- **Headless Chromium only.** No Safari or Firefox, no real phone. Headless
  rendering can differ from a visible browser in paint timing.
- **Production kept changing.** mielenosoitukset.fi deploys from `main`
  several times a day, and the run spans two days, so its samples come from
  more than one build. Each chunk records the build (from `/health`) at its
  start and end; when the two differ, which samples came from which build is
  not known. The results describe the site as it was deployed during the run,
  not one fixed version. Competitor sites can change in the same way without
  any record.
- **Small sample.** 15 counted runs per cell give stable medians but wide
  95th percentiles. Differences whose bootstrap interval contains 0 are
  reported as no measured difference.
- **Different pages, different content.** Each site shows its own events, so
  the pages differ in length, images and number of items. Search for
  "ilmasto" returns different numbers of results on each site. The benchmark
  measures each site's real page for the same task, not the same document.
- **Snapshot of live sites.** Sites can deploy during the run. The result
  records mielenosoitukset.fi's build at the start and end of every chunk; for
  the other sites, changes during the run cannot be seen.
- **Consent.** Cold loads are visits that have not answered a consent banner.
  Warm loads follow a "decline non-essential" click where a site offers one,
  so warm differs from cold by both cache and consent state. Nothing was
  accepted.
- **Heading visible** is this benchmark's own approximation of when the event
  heading is painted (see 3.3). It is comparable between sites here, not with
  other tools' numbers.
- **No lab INP.** Responsiveness is only in the field data.
- **Steps not measured** are not counted as slow: ticketmaster.fi event
  detail (HTTP 403) and search on tapahtumat.hel.fi and vasemmisto.fi (no
  URL-addressable search).
- **Production only while healthy.** mielenosoitukset.fi was measured only
  while the site did not challenge visitors and production was healthy (see 3.1), so its lab
  numbers describe normal conditions, not the challenge windows.
- **Beacon asymmetry.** mielenosoitukset.fi's analytics calls are blocked and
  most other sites' analytics are not (see 3.1).
- **Field data.** CrUX covers Chrome users who share usage statistics, over the
  28 days from 2026-11-12 to 2026-12-09, and each site has its own audience: a site used
  mostly on fast desktop connections looks faster than one used mostly on
  phones. PageSpeed Insights rounds the values it shows. CrUX History and the
  CrUX API need a key and were not used, so there is no trend. A missing value
  means too few samples, never slow.
- **Challenge windows.** During traffic surges mielenosoitukset.fi shows
  first-time visitors a Cloudflare challenge page. During those windows a
  first-time visitor to `/` gets a challenge page first, which this
  benchmark does not measure. CrUX may count the challenge navigation, so the
  field values for `/` can include it (see section 2).
- **No claim beyond the sample.** "Fastest" below means fastest among these
  five sites, for these pages, under these conditions, on these days.

## 5. Reproducing

The runner and its inputs are in `scripts/perf/competitors/`:

```bash
cd scripts/perf/competitors && npm ci
```

```bash
node scripts/perf/competitors/journeys.mjs --verify
```

```bash
MOSO_PROD_GATE=<gate file> MOSO_PROD_WINDOWS=<ledger> MOSO_OWNER_SESSION=<session id> scripts/perf/competitors/run-chunks.sh <private dir>/lab-<date>
```

The three values are the mission's private production-testing gate file and
test-window ledger in the local lab and the session that owns the
run. Without them no production page is loaded; to run the competitor sites alone,
call `journeys.mjs` with `--sites` that leaves out `mielenosoitukset`.

The run writes its files outside the repository, because they hold machine
and production-traffic figures. `publish.mjs` makes the public copies:

```bash
node scripts/perf/competitors/publish.mjs <private dir>/lab-<date> docs/performance/velocity/benchmark-results/competitors/lab-<date>
node scripts/perf/competitors/report.mjs docs/performance/velocity/benchmark-results/competitors/<result>.json docs/performance/velocity/benchmark-results/competitors/field-crux-2026-12-11.json
```

`--verify` loads every journey URL once without throttling and prints status,
title and whether the event heading was found; run it first, because event
pages expire. `run-chunks.sh` runs `journeys.mjs` once per chunk under the
shared lock, appending samples to `<base>.ndjson` and one metadata line per
chunk to `<base>.chunks.ndjson`, and finally merges them into `<base>.json`
with `journeys.mjs --summarize <base>`. The full run takes several hours of
measuring, plus waits for the lock, the production gate, the night stop and
retakes of provisional chunks. The driver skips chunks already in the results,
so after a stop it is started again with the same arguments. `RUNS`,
`RETAKE_ROUNDS` and `MAX_LOAD` (an optional load gate at chunk start) change
its defaults; `journeys.mjs` alone takes `--sites`, `--steps`, `--profiles`,
`--runs` and `--run-offset`, and `MOSO_PROVISIONAL_LOAD` changes the
provisional threshold. The result files in this repository are the public
copies that `publish.mjs` makes from the run's own files: every page timing,
label and file hash, but not the machine load, CPU figures or production
request counts, which stay in the mission's private records.

`journeys.mjs` and `analysis.mjs` take their conditions, collector, statistics
and sample rules from the mission harness (`scripts/perf/bench.config.json`,
`lib/collector.mjs`, `lib/stats.mjs`, `lib/validity.mjs`) when they are on the
branch, and otherwise from the copies next to them (`conditions.json`,
`collector-mirror.mjs`, `stats-mirror.mjs`, `validity-mirror.mjs`, copied from
the harness at commit 9cdaef8c).
Each result file names the files that ran and their SHA-256, so a reader can
tell which was used. `journeys.mjs` changed during the run: after the first
chunk it gained the provisional rule, which decides where a chunk's samples
are kept but not how they are measured, and later only comments and the
machine label changed. `sites.json` changed once, in a descriptive note. Nothing that is
measured changed.

Files:

| File | Content |
| --- | --- |
| `benchmark-results/competitors/field-crux-2026-12-11.json` | CrUX values for all 19 candidate URLs, raw strings and parsed numbers |
| `benchmark-results/competitors/<!--LAB_FILE-->.json` | Lab run metadata and summary (percentiles, comparisons, outcome counts) |
| `benchmark-results/competitors/<!--LAB_FILE-->.ndjson` | Every sample from the chunks that were kept, one per line; the analysis rules mark warm-up, failed, blocked and invalid samples, which no table counts |
| `benchmark-results/competitors/<!--LAB_FILE-->.chunks.ndjson` | One line per locked chunk: start and end, browser, file hashes, mielenosoitukset.fi build and `/` challenge state |
| `scripts/perf/competitors/sites.json` | Included sites, journey URLs, reasons for steps that are not measurable |
| `scripts/perf/competitors/journeys.mjs` | Lab runner (one chunk per call; `--summarize` merges) |
| `scripts/perf/competitors/run-chunks.sh` | Full run as chunks in turns of the lab queue, with retakes of provisional chunks |
| `scripts/perf/competitors/prod-guard.mjs` | Production testing protocol: gate, address check, counted budget, auto-pause, test-window records |
| `benchmark-results/competitors/<!--LAB_FILE-->.aborted.ndjson` | Chunks that were paused and run again, with the reason (present only if any were) |
| `benchmark-results/competitors/<!--LAB_FILE-->.provisional.ndjson`, `.provisional.samples.ndjson` | Chunks taken on a busy machine and their samples, kept apart from the results |
| `scripts/perf/competitors/publish.mjs` | Public copies of the result files, without machine and production-traffic figures |
| `scripts/perf/competitors/analysis.mjs` | Sample rules: warm-up, failed, blocked and invalid samples, equal-n comparisons |
| `scripts/perf/competitors/report.mjs` | Tables in this document from a result file and its samples |
| `scripts/perf/competitors/psi-field-extract.js` | Reads the CrUX panel of a PageSpeed Insights page |
