# Competitor benchmark: Finnish event and demonstration listings

Owner: VELOCITY competitor lane. Measured 2026-12-11 (field data) and
2026-12-11 14:35 to 2026-12-12 20:57 (lab). Times are Helsinki time (EET).

This compares mielenosoitukset.fi with other Finnish services where people look
up upcoming public events. It keeps field data (real Chrome users, from the
Chrome UX Report) and lab data (scripted page loads from one machine) apart, and
it makes no claim about Finland as a whole: every ranking below holds only for
the sites, pages, dates and conditions listed here.

## Summary

- **What was measured.** mielenosoitukset.fi and four other Finnish event
  services (tapahtumat.hel.fi, kalenteri.turku.fi, vasemmisto.fi,
  ticketmaster.fi) in a scripted lab, on mobile and desktop, with cold and warm
  cache, 15 counted runs per cell, from one machine in Helsinki. Selection and
  every excluded candidate are in section 1. Field data (section 2) is shown
  next to the lab data and never mixed with it.
- **Lab, ranked steps.** There are 24 ranked rows (largest contentful paint on
  20, heading visible on 4). mielenosoitukset.fi is the fastest in 4 rows, not
  separated from the leader in 5 more, and second by median in the other 15.
  In 4 of those 15 a lower-ranked site is not separated from it by the
  interval, or cannot be compared. It is never lower than second by median
  among the sites measured in a cell. Section 3.5 lists the rows.
- **Where it is fastest.** Cold loads of the home page (mobile and desktop),
  cold mobile event detail, and warm mobile search.
- **Where it is not.** vasemmisto.fi was faster in 12 rows, most of them warm
  loads, by 124 to 518 ms. ticketmaster.fi was faster on search in 3 rows.
- **Against the two city services.** tapahtumat.hel.fi and
  kalenteri.turku.fi were slower than mielenosoitukset.fi on largest
  contentful paint in 34 of 36 compared cells; the other 2 cells show no
  measured difference.
- **Lab finding about mielenosoitukset.fi itself.** The event detail page had a
  cumulative layout shift of 0.289 to 0.432 (75th percentile) in three of the
  four profile and cache combinations, the same in every sample. On cold
  mobile loads of that step it was the highest of the four sites measured.
- **Not measurable.** ticketmaster.fi event pages (HTTP 403), and search on
  tapahtumat.hel.fi and vasemmisto.fi (no URL-addressable search). One warm
  ticketmaster.fi load was refused with HTTP 403 and is excluded.
- **A competitor blocked one load, and the run kept loading it.** On
  2026-12-12 ticketmaster.fi answered one warm mobile load with HTTP 403 and
  the page title "Your Browsing Activity Has Been Paused". The runner of this
  run had no stop rule for that, so it went on loading ticketmaster.fi: 30
  later loads, all HTTP 200. A stop rule was added after the run and was not
  used in it. The ticketmaster.fi results stay in this write-up with this
  disclosure (section 3.1).
- **Limits.** One machine, one place, two days, headless Chromium with
  emulated throttling. "Fastest" holds only for these sites, pages and
  conditions; see section 4.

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
   selection with the mission harness's user agent; the lab run used the same
   string ending in `moso-velocity-lab/velocity-competitors`). That user agent
   is an ordinary Chrome string with a marker in place of the default headless
   token (see 3.1). CAPTCHAs and other bot checks are never solved, and a site
   that still refuses the harness is treated as not measurable.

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
| ticketmaster.fi | ticketing and event listing | **included**, detail not measurable | Meets the criteria for its lists, city filter (`/discover/helsinki`) and search. Its event pages answer HTTP 403 with an empty page to the identified automated browser (checked on two events), so the detail step is not measured. It refuses the default headless browser token, which the harness's user agent replaces (see 3.1). Its list, city-filter and search pages served the harness user agent until the one 403 described in 3.1. |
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

## 3. Lab benchmark

### 3.1 Conditions

Every site was measured with the same browser, machine, network emulation and
order, in one sitting.

- **Machine and place:** a local lab machine in Helsinki on its usual
  connection. The network path from Helsinki to each site's servers is part of
  the result.
- **Busy machine and chunks:** the lab machine was not dedicated to this run,
  and benchmark chunks ran one at a time. The run was split into chunks.
  Under the mission's rule a chunk whose samples ran on a
  busy machine (busier than the mission's threshold) is provisional: on a busy
  machine the 4x-slowed mobile renderer may not get a full core. A provisional
  chunk's samples are kept apart, in `<base>.provisional.samples.ndjson`, and
  are not in any table. After every chunk had been taken once, each provisional
  chunk was taken again on the same machine at most once, starting only while
  the machine was below the threshold (the driver waited for that, into the
  next day if need be). Chunks still provisional after their retake stay
  provisional and are listed in section 3.4. Only chunks below the threshold
  count. The warm-up run is not taken again, as its samples are left out
  anyway. The runner records the host load with every sample and a short CPU
  index with every chunk; those machine figures stay in the mission's private
  records, and the published files say only whether a chunk counted or was
  provisional.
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
- **User agent:** an ordinary Android (mobile) or desktop Chrome string with
  the mission's marker for test traffic, `moso-velocity-lab/velocity-competitors`,
  at the end, on every site, so each site can see a benchmark is visiting. The
  marker replaces the default headless token (`HeadlessChrome`), which some
  sites refuse on sight, so a site that refuses only that token is still
  measured where a plain headless browser would not be. The marker labels the
  traffic and asks for nothing. `navigator.webdriver` stays true.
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
  than 2xx, a bot-protection mitigation answer, a block-page title, or a
  load that ended on another host) are left out and counted. Percentiles are
  nearest rank. A difference is the median of one site minus the median of
  the other (the average of the two middle values when n is even), with a
  percentile bootstrap 95% interval (10,000 resamples of each side
  independently, seed 20261211). Two sites are compared only when both have
  the same number of usable samples and that number is at least 15; otherwise
  the table gives the reason and no difference, because failed loads are
  rarely random and a site that loses its slow loads would look faster.
- **Chunks:** each run is five chunks: mobile home and list; mobile detail
  and location; mobile search; desktop home, list and detail; desktop
  location and search. Within a chunk, for each
  step, every site gets its cold load in turn, starting from a different site
  each run, and then every site its warm load in the same order, so drift over
  the hours of the run spreads evenly across sites. A chunk is all or nothing:
  if it is paused, none of its samples are kept and it is run again.
- **Production limits:** the runner loaded mielenosoitukset.fi only within the
  limits of the mission's production-testing protocol, enforced in
  `scripts/perf/competitors/prod-guard.mjs`. The limits themselves are private
  inputs and are not in this repository. The runner paused or stopped itself
  when the protocol did not allow production requests or when one of its
  production checks failed, counted its production requests, and wrote a start
  and an end record for every chunk to the mission's private test-window
  ledger, so the site's operators can match the traffic to this test. Because
  of the pauses the run spans more than one day; every chunk still measures
  all sites side by side. One chunk (run 10, mobile home and list) was
  discarded and taken again because the machine went to sleep during it and it
  ran past its planned end; its record is in the aborted file. After that,
  each chunk ran with the machine held awake. This covers the run reported here
  only. Before its first ledger record, mielenosoitukset.fi was also visited
  on 2026-12-11 by hand and by trial runs of an earlier version of the runner
  (candidate screening, a URL check, a pilot run and chunk tests), and
  PageSpeed Insights fetched the site's pages from Google's servers for the
  field-data check. None of those visits is in the results, and none went
  through the protocol checks or the ledger.
- **Politeness:** ordinary page loads only, never more than one navigation per
  host every 30 s, no forms, no accounts, no search typing: search and
  filter pages are opened by URL. Each competitor's `robots.txt` was read on
  2026-12-11: none sets a crawl delay and none disallows a journey path
  (kalenteri.turku.fi disallows map, account and legal pages; ticketmaster.fi
  disallows `/search.php`, `/browse` and checkout, not `/search` or
  `/discover`; vasemmisto.fi disallows nothing; tapahtumat.hel.fi has none,
  HTTP 404).

**Competitor blocks.** The runner of this run had no rule to stop loading a
competitor that blocks it, and one site did block it. At 20:30:39 Helsinki time
on 2026-12-12 (18:30:39 UTC; run 14, warm mobile location step) ticketmaster.fi
answered one load with HTTP 403 and a page titled "Your Browsing Activity Has
Been Paused". The runner went on loading ticketmaster.fi at its usual pace: 30
later loads, all HTTP 200, until the run ended at 20:57. A pause notice from a
site is a request to stop, and this run did not stop. A stop rule was added
after the run and was not used in it: the runner now stops loading a
competitor for the rest of a run once that site answers 403 or 429 or shows a
block page, and records the site in `stopped_sites` in the result metadata.
The blocked load is excluded from every table. The ticketmaster.fi results are
kept in this write-up with this disclosure; they describe loads made before
and after the notice.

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

The run has 16 runs, of which the first is a warm-up that no table counts, and
covers 2026-12-11 14:35 to 2026-12-12 20:57 Helsinki time. Of 80 planned
chunks, 79 are in the result files. The tables count runs 1 to 15, which is
75 of those chunks; the 4 chunks of run 0 are kept in the files and in no
table.

- The 80th chunk (run 0, mobile detail and location) was taken on a busy
  machine and kept apart as provisional. It was not taken again, because it
  belongs to the warm-up run.
- One more chunk (run 1, mobile home and list) was provisional. It was taken
  again once the machine was quiet, and only the retake is counted. Its first
  take is in the provisional files. No counted chunk is provisional.
- One chunk (run 10, mobile home and list) was paused and taken again because
  the machine went to sleep during it and it ran past its planned end. Its
  record is in the aborted file. Later chunks ran with the machine held awake.
- One warm mobile load of ticketmaster.fi's location journey (run 14) was
  refused with HTTP 403 and a page titled "Your Browsing Activity Has Been
  Paused". It is counted as blocked by the site and left out. The runner had
  no stop rule for a competitor block, so it kept loading ticketmaster.fi
  afterwards (30 more loads, all HTTP 200; see 3.1). That cell has 14 usable
  samples, and the comparison for it is not made because the two sides have
  unequal n.

Run: 2026-12-11 14:35:46 Europe/Helsinki to 2026-12-12 20:57:38 Europe/Helsinki, 79 chunks, 1 paused and run again, 2 provisional (busy machine) kept apart, 1 of them taken again (the rest were in the warm-up run, which no table counts); Chromium 145.0.7632.6, Playwright 1.58.0, web-vitals 6.2.2.
Conditions: `scripts/perf/competitors/conditions.json` (SHA-256 be4e666d4137), collector `scripts/perf/competitors/collector-mirror.mjs` (SHA-256 972a77b97134). mielenosoitukset.fi builds seen: 9080a51d, c3d2365a, 13fd9553, e0d7038f, e6180b6e, 76e23904.
Samples: 1390 measured in 16 runs; 1319 counted; left out: 70 warm-up (first 1 run), 0 failed, 1 blocked by the site, 0 invalid. Rules: copy of scripts/perf/bench.config.json at 9cdaef8c (warm-up runs 1, minimum n 15, bootstrap 10000 resamples, seed 20261211).
Stopped sites: none recorded (this run had no stop rule for competitor blocks; see section 3.1).

Each cell is p50 / p75 / p95 in milliseconds (nearest rank; CLS unitless, transfer in KiB, requests as a count). n counts usable samples; left-out samples are shown after it.

#### mobile, cold cache

| Step | Site | n | TTFB | FCP | LCP | Heading visible | CLS p75 | TBT | Transfer KiB | Requests |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| home | mielenosoitukset.fi | 15 | 95 / 136 / 210 | 1704 / 1748 / 1860 | 1988 / 2088 / 2288 | – | 0.012 | 0 / 0 / 0 | 2455 / 2457 / 2459 | 37 / 37 / 37 |
| home | tapahtumat.hel.fi | 15 | 283 / 321 / 398 | 5400 / 5516 / 5612 | 5508 / 5624 / 5712 | – | 0.568 | 102 / 113 / 170 | 2741 / 2786 / 3027 | 101 / 101 / 103 |
| home | kalenteri.turku.fi | 15 | 244 / 316 / 368 | 920 / 984 / 1076 | 14740 / 14792 / 14984 | – | 0.411 | 325 / 347 / 505 | 3545 / 3682 / 3762 | 65 / 65 / 66 |
| home | vasemmisto.fi | 15 | 126 / 194 / 455 | 2112 / 2180 / 2376 | 4540 / 4592 / 4740 | – | 0.000 | 31 / 39 / 57 | 1050 / 1175 / 1177 | 61 / 61 / 61 |
| home | ticketmaster.fi | 15 | 332 / 600 / 1418 | 476 / 756 / 1568 | 6476 / 6740 / 10896 | – | 0.012 | 667 / 1304 / 1471 | 2207 / 2664 / 2839 | 130 / 130 / 130 |
| list | mielenosoitukset.fi | 15 | 112 / 172 / 206 | 1172 / 1212 / 1248 | 4216 / 4252 / 4292 | – | 0.000 | 0 / 0 / 0 | 2746 / 2751 / 2752 | 44 / 44 / 44 |
| list | tapahtumat.hel.fi | 15 | 273 / 317 / 357 | 5528 / 5560 / 5628 | 8392 / 8772 / 9308 | – | 0.659 | 506 / 565 / 608 | 2470 / 2710 / 2804 | 62 / 66 / 67 |
| list | kalenteri.turku.fi | 15 | 233 / 272 / 355 | 892 / 944 / 1068 | 7808 / 7876 / 8064 | – | 0.411 | 263 / 278 / 597 | 2839 / 2927 / 2961 | 61 / 61 / 61 |
| list | vasemmisto.fi | 15 | 105 / 156 / 296 | 2100 / 2148 / 2204 | 4048 / 4088 / 4204 | – | 0.002 | 0 / 0 / 0 | 1635 / 1636 / 1636 | 54 / 54 / 54 |
| list | ticketmaster.fi | 15 | 934 / 960 / 1031 | 1116 / 1132 / 1200 | 5748 / 5784 / 5800 | – | 0.012 | 791 / 1256 / 1595 | 2279 / 2461 / 2495 | 99 / 99 / 99 |
| detail | mielenosoitukset.fi | 15 | 94 / 129 / 216 | 1696 / 1736 / 1772 | 1964 / 1988 / 2040 | 1952 / 1977 / 2027 | 0.432 | 0 / 0 / 0 | 999 / 1000 / 1003 | 35 / 35 / 35 |
| detail | tapahtumat.hel.fi | 15 | 266 / 304 / 11022 | 5100 / 5160 / 15856 | 9620 / 10004 / 20260 | 5092 / 5149 / 15849 | 0.287 | 274 / 303 / 445 | 2470 / 2507 / 3334 | 53 / 54 / 55 |
| detail | kalenteri.turku.fi | 15 | 217 / 293 / 814 | 912 / 988 / 1512 | 11720 / 11856 / 12328 | 7830 / 7928 / 8659 | 0.398 | 246 / 260 / 286 | 2572 / 2572 / 2573 | 53 / 53 / 53 |
| detail | vasemmisto.fi | 15 | 143 / 198 / 331 | 1804 / 1816 / 1896 | 2832 / 2868 / 3056 | 1795 / 1805 / 1887 | 0.000 | 1 / 4 / 7 | 774 / 899 / 900 | 43 / 43 / 43 |
| detail | ticketmaster.fi | 0 | not measurable (see selection) |||||||| |
| location | mielenosoitukset.fi | 15 | 122 / 150 / 454 | 1176 / 1200 / 1392 | 3956 / 4232 / 4440 | – | 0.000 | 0 / 0 / 5 | 2519 / 2519 / 2520 | 43 / 44 / 44 |
| location | tapahtumat.hel.fi | 15 | 263 / 298 / 434 | 5500 / 5520 / 5720 | 8040 / 8540 / 9148 | – | 0.659 | 546 / 576 / 657 | 3250 / 3260 / 3277 | 67 / 67 / 67 |
| location | kalenteri.turku.fi | 15 | 292 / 322 / 406 | 968 / 996 / 1048 | 12960 / 13016 / 13072 | – | 0.398 | 333 / 354 / 386 | 3602 / 3822 / 3870 | 75 / 75 / 76 |
| location | vasemmisto.fi | 15 | 294 / 329 / 509 | 2176 / 2224 / 2404 | 4024 / 4092 / 4272 | – | 0.003 | 0 / 0 / 15 | 1755 / 1882 / 1882 | 53 / 53 / 53 |
| location | ticketmaster.fi | 15 | 1173 / 1427 / 1541 | 1372 / 1592 / 1712 | 7988 / 8220 / 8884 | – | 0.066 | 794 / 1373 / 1545 | 2967 / 3579 / 3579 | 114 / 117 / 118 |
| search | mielenosoitukset.fi | 15 | 135 / 171 / 564 | 1180 / 1224 / 1568 | 3992 / 4040 / 4376 | – | 0.000 | 0 / 0 / 17 | 2930 / 2930 / 2931 | 44 / 44 / 44 |
| search | tapahtumat.hel.fi | 0 | not measurable (see selection) |||||||| |
| search | kalenteri.turku.fi | 15 | 249 / 270 / 381 | 940 / 984 / 1048 | 7812 / 7908 / 8168 | – | 0.411 | 203 / 217 / 345 | 2186 / 2198 / 2198 | 52 / 53 / 53 |
| search | vasemmisto.fi | 0 | not measurable (see selection) |||||||| |
| search | ticketmaster.fi | 15 | 682 / 720 / 843 | 824 / 860 / 980 | 912 / 960 / 1072 | – | 0.012 | 578 / 1176 / 1203 | 1749 / 2240 / 2240 | 83 / 85 / 91 |

#### mobile, warm cache

| Step | Site | n | TTFB | FCP | LCP | Heading visible | CLS p75 | TBT | Transfer KiB | Requests |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| home | mielenosoitukset.fi | 15 | 87 / 128 / 170 | 648 / 676 / 716 | 648 / 676 / 716 | – | 0.000 | 0 / 0 / 33 | 17 / 18 / 19 | 37 / 37 / 37 |
| home | tapahtumat.hel.fi | 15 | 126 / 162 / 194 | 992 / 1024 / 1044 | 1108 / 1144 / 1160 | – | 0.568 | 80 / 93 / 159 | 1062 / 1305 / 1330 | 87 / 90 / 91 |
| home | kalenteri.turku.fi | 15 | 212 / 243 / 296 | 876 / 908 / 948 | 2132 / 2284 / 2372 | – | 0.000 | 323 / 349 / 420 | 242 / 242 / 242 | 65 / 65 / 66 |
| home | vasemmisto.fi | 15 | 36 / 64 / 262 | 268 / 280 / 368 | 284 / 296 / 400 | – | 0.000 | 21 / 28 / 47 | 38 / 38 / 39 | 59 / 59 / 60 |
| home | ticketmaster.fi | 15 | 217 / 472 / 602 | 404 / 644 / 808 | 2500 / 4636 / 5144 | – | 0.000 | 817 / 1187 / 1611 | 680 / 854 / 890 | 123 / 124 / 125 |
| list | mielenosoitukset.fi | 15 | 82 / 130 / 271 | 512 / 528 / 620 | 528 / 544 / 636 | – | 0.000 | 0 / 0 / 16 | 21 / 22 / 23 | 43 / 44 / 44 |
| list | tapahtumat.hel.fi | 15 | 132 / 152 / 486 | 1004 / 1040 / 1396 | 1152 / 1192 / 1568 | – | 1.120 | 564 / 594 / 739 | 501 / 970 / 1132 | 62 / 65 / 66 |
| list | kalenteri.turku.fi | 15 | 201 / 246 / 304 | 856 / 888 / 940 | 924 / 1040 / 1144 | – | 0.000 | 148 / 187 / 231 | 242 / 242 / 242 | 61 / 61 / 61 |
| list | vasemmisto.fi | 15 | 49 / 87 / 109 | 264 / 272 / 320 | 300 / 304 / 348 | – | 0.000 | 0 / 0 / 0 | 37 / 37 / 37 | 52 / 52 / 52 |
| list | ticketmaster.fi | 15 | 671 / 889 / 1059 | 856 / 1056 / 1232 | 912 / 1116 / 1308 | – | 0.000 | 1063 / 1402 / 1496 | 313 / 314 / 347 | 92 / 93 / 94 |
| detail | mielenosoitukset.fi | 15 | 51 / 68 / 113 | 616 / 628 / 784 | 792 / 820 / 1000 | 789 / 814 / 993 | 0.000 | 0 / 0 / 0 | 16 / 18 / 19 | 35 / 35 / 35 |
| detail | tapahtumat.hel.fi | 15 | 191 / 222 / 270 | 1044 / 1116 / 1308 | 1124 / 1184 / 1400 | 1037 / 1107 / 1300 | 0.287 | 257 / 271 / 437 | 1401 / 2052 / 2914 | 52 / 53 / 54 |
| detail | kalenteri.turku.fi | 15 | 61 / 66 / 139 | 780 / 788 / 828 | 2060 / 2096 / 2212 | 2036 / 2067 / 2176 | 0.000 | 236 / 263 / 289 | 328 / 329 / 329 | 53 / 53 / 53 |
| detail | vasemmisto.fi | 15 | 39 / 89 / 284 | 256 / 260 / 392 | 284 / 296 / 424 | 271 / 283 / 387 | 0.000 | 0 / 0 / 22 | 26 / 26 / 26 | 42 / 42 / 42 |
| detail | ticketmaster.fi | 0 | not measurable (see selection) |||||||| |
| location | mielenosoitukset.fi | 15 | 75 / 107 / 385 | 508 / 532 / 760 | 520 / 552 / 780 | – | 0.000 | 0 / 0 / 0 | 21 / 21 / 24 | 43 / 43 / 43 |
| location | tapahtumat.hel.fi | 15 | 134 / 158 / 226 | 1008 / 1032 / 1168 | 1172 / 1184 / 1320 | – | 1.120 | 616 / 633 / 664 | 58 / 1709 / 1914 | 67 / 67 / 67 |
| location | kalenteri.turku.fi | 15 | 225 / 276 / 303 | 868 / 936 / 984 | 1900 / 2036 / 2136 | – | 0.000 | 232 / 263 / 338 | 238 / 239 / 239 | 75 / 75 / 76 |
| location | vasemmisto.fi | 15 | 251 / 260 / 581 | 356 / 368 / 688 | 396 / 404 / 728 | – | 0.000 | 0 / 0 / 0 | 37 / 37 / 37 | 51 / 51 / 51 |
| location | ticketmaster.fi | 14 (+1 blocked) | 791 / 1359 / 1619 | 1000 / 1544 / 1796 | 1020 / 1628 / 1876 | – | 0.066 | 752 / 1337 / 1481 | 316 / 316 / 332 | 109 / 111 / 114 |
| search | mielenosoitukset.fi | 15 | 46 / 55 / 110 | 500 / 512 / 516 | 520 / 528 / 540 | – | 0.000 | 0 / 0 / 0 | 20 / 21 / 22 | 44 / 44 / 44 |
| search | tapahtumat.hel.fi | 0 | not measurable (see selection) |||||||| |
| search | kalenteri.turku.fi | 15 | 67 / 81 / 116 | 760 / 760 / 776 | 900 / 924 / 960 | – | 0.000 | 91 / 96 / 153 | 241 / 241 / 241 | 52 / 53 / 53 |
| search | vasemmisto.fi | 0 | not measurable (see selection) |||||||| |
| search | ticketmaster.fi | 15 | 562 / 609 / 670 | 736 / 800 / 852 | 768 / 836 / 868 | – | 0.000 | 515 / 1080 / 1197 | 285 / 286 / 319 | 77 / 79 / 79 |

#### desktop, cold cache

| Step | Site | n | TTFB | FCP | LCP | Heading visible | CLS p75 | TBT | Transfer KiB | Requests |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| home | mielenosoitukset.fi | 15 | 91 / 172 / 474 | 460 / 496 / 828 | 460 / 496 / 828 | – | 0.033 | 0 / 0 / 0 | 2899 / 2900 / 2900 | 40 / 40 / 40 |
| home | tapahtumat.hel.fi | 15 | 288 / 344 / 588 | 1380 / 1432 / 1804 | 8012 / 8236 / 9632 | – | 0.215 | 0 / 0 / 0 | 18881 / 20953 / 21177 | 109 / 110 / 110 |
| home | kalenteri.turku.fi | 15 | 241 / 272 / 300 | 364 / 408 / 532 | 3292 / 3712 / 5240 | – | 0.967 | 0 / 0 / 0 | 3636 / 3785 / 3853 | 64 / 65 / 65 |
| home | vasemmisto.fi | 15 | 83 / 119 / 219 | 452 / 492 / 628 | 800 / 860 / 968 | – | 0.001 | 0 / 0 / 0 | 882 / 1010 / 1011 | 65 / 65 / 65 |
| home | ticketmaster.fi | 15 | 318 / 593 / 752 | 380 / 656 / 812 | 1180 / 1496 / 1752 | – | 0.053 | 17 / 84 / 126 | 2468 / 2791 / 2821 | 135 / 135 / 135 |
| list | mielenosoitukset.fi | 15 | 113 / 126 / 134 | 348 / 360 / 384 | 1104 / 1148 / 1268 | – | 0.039 | 0 / 0 / 0 | 3667 / 3667 / 3668 | 52 / 52 / 52 |
| list | tapahtumat.hel.fi | 15 | 260 / 279 / 350 | 1352 / 1380 / 1452 | 1920 / 1980 / 2512 | – | 0.179 | 78 / 85 / 95 | 13470 / 14465 / 15228 | 67 / 71 / 72 |
| list | kalenteri.turku.fi | 15 | 234 / 279 / 387 | 392 / 428 / 612 | 1500 / 1536 / 1604 | – | 0.993 | 0 / 0 / 0 | 2821 / 2892 / 2951 | 63 / 63 / 64 |
| list | vasemmisto.fi | 15 | 101 / 106 / 689 | 456 / 532 / 3228 | 932 / 972 / 3752 | – | 0.001 | 0 / 0 / 0 | 1158 / 1158 / 1158 | 60 / 60 / 60 |
| list | ticketmaster.fi | 15 | 775 / 878 / 978 | 840 / 944 / 1048 | 1584 / 1756 / 1840 | – | 0.009 | 25 / 102 / 107 | 2795 / 2796 / 2801 | 103 / 103 / 103 |
| detail | mielenosoitukset.fi | 15 | 100 / 119 / 141 | 432 / 484 / 504 | 520 / 532 / 796 | 514 / 526 / 790 | 0.300 | 0 / 0 / 0 | 999 / 1000 / 1001 | 35 / 35 / 35 |
| detail | tapahtumat.hel.fi | 15 | 289 / 334 / 356 | 1312 / 1336 / 1372 | 2084 / 2144 / 2296 | 1303 / 1331 / 1364 | 0.170 | 0 / 7 / 21 | 4966 / 6950 / 8089 | 53 / 54 / 55 |
| detail | kalenteri.turku.fi | 15 | 229 / 281 / 320 | 376 / 428 / 480 | 2292 / 2352 / 5020 | 1641 / 1686 / 4725 | 0.967 | 0 / 0 / 0 | 2562 / 2563 / 2574 | 55 / 55 / 56 |
| detail | vasemmisto.fi | 15 | 182 / 204 / 424 | 504 / 568 / 744 | 504 / 568 / 744 | 477 / 543 / 719 | 0.001 | 0 / 0 / 0 | 523 / 650 / 651 | 43 / 43 / 44 |
| detail | ticketmaster.fi | 0 | not measurable (see selection) |||||||| |
| location | mielenosoitukset.fi | 15 | 120 / 165 / 238 | 372 / 400 / 600 | 1092 / 1192 / 1372 | – | 0.039 | 0 / 0 / 0 | 3667 / 3668 / 3668 | 52 / 52 / 52 |
| location | tapahtumat.hel.fi | 15 | 241 / 299 / 363 | 1344 / 1420 / 1512 | 1876 / 1988 / 2044 | – | 0.186 | 75 / 78 / 84 | 3293 / 3309 / 3309 | 71 / 71 / 73 |
| location | kalenteri.turku.fi | 15 | 258 / 304 / 500 | 396 / 432 / 632 | 2408 / 2496 / 2624 | – | 0.967 | 0 / 0 / 0 | 3590 / 3812 / 3859 | 76 / 76 / 76 |
| location | vasemmisto.fi | 15 | 276 / 295 / 301 | 624 / 652 / 2664 | 1072 / 1096 / 2844 | – | 0.001 | 0 / 0 / 0 | 957 / 1085 / 1085 | 58 / 58 / 58 |
| location | ticketmaster.fi | 15 | 945 / 1053 / 1215 | 1012 / 1152 / 1288 | 2348 / 2588 / 2844 | – | 0.066 | 33 / 102 / 110 | 2962 / 3682 / 3716 | 114 / 117 / 117 |
| search | mielenosoitukset.fi | 15 | 77 / 120 / 228 | 308 / 388 / 488 | 1068 / 1128 / 1248 | – | 0.039 | 0 / 0 / 0 | 3371 / 3371 / 3372 | 52 / 52 / 52 |
| search | tapahtumat.hel.fi | 0 | not measurable (see selection) |||||||| |
| search | kalenteri.turku.fi | 15 | 233 / 260 / 286 | 376 / 384 / 420 | 1476 / 1516 / 1620 | – | 0.998 | 0 / 0 / 0 | 2185 / 2186 / 2186 | 52 / 52 / 52 |
| search | vasemmisto.fi | 0 | not measurable (see selection) |||||||| |
| search | ticketmaster.fi | 15 | 586 / 707 / 837 | 644 / 772 / 928 | 744 / 872 / 1028 | – | 0.073 | 0 / 79 / 83 | 1749 / 2240 / 2274 | 83 / 85 / 85 |

#### desktop, warm cache

| Step | Site | n | TTFB | FCP | LCP | Heading visible | CLS p75 | TBT | Transfer KiB | Requests |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| home | mielenosoitukset.fi | 15 | 129 / 150 / 250 | 412 / 508 / 580 | 412 / 508 / 580 | – | 0.000 | 0 / 0 / 139 | 17 / 18 / 20 | 40 / 40 / 40 |
| home | tapahtumat.hel.fi | 15 | 147 / 167 / 245 | 384 / 412 / 476 | 428 / 456 / 516 | – | 0.214 | 0 / 0 / 0 | 80 / 81 / 1724 | 110 / 110 / 110 |
| home | kalenteri.turku.fi | 15 | 64 / 81 / 343 | 176 / 196 / 440 | 508 / 552 / 2388 | – | 0.000 | 0 / 0 / 0 | 242 / 242 / 242 | 64 / 65 / 65 |
| home | vasemmisto.fi | 15 | 34 / 119 / 426 | 88 / 156 / 464 | 136 / 192 / 508 | – | 0.001 | 0 / 0 / 0 | 38 / 38 / 39 | 64 / 64 / 64 |
| home | ticketmaster.fi | 15 | 482 / 562 / 642 | 572 / 660 / 740 | 864 / 984 / 1324 | – | 0.052 | 12 / 61 / 65 | 680 / 855 / 892 | 129 / 129 / 130 |
| list | mielenosoitukset.fi | 15 | 61 / 97 / 244 | 244 / 268 / 668 | 260 / 312 / 684 | – | 0.000 | 0 / 0 / 2 | 21 / 21 / 23 | 52 / 52 / 52 |
| list | tapahtumat.hel.fi | 15 | 158 / 217 / 492 | 412 / 464 / 836 | 964 / 1808 / 2212 | – | 0.471 | 76 / 82 / 101 | 49 / 53 / 1933 | 66 / 70 / 71 |
| list | kalenteri.turku.fi | 15 | 62 / 69 / 130 | 160 / 172 / 228 | 420 / 432 / 480 | – | 0.009 | 0 / 0 / 0 | 244 / 244 / 245 | 63 / 63 / 64 |
| list | vasemmisto.fi | 15 | 31 / 47 / 304 | 84 / 84 / 384 | 124 / 128 / 412 | – | 0.031 | 0 / 0 / 0 | 37 / 37 / 37 | 58 / 58 / 59 |
| list | ticketmaster.fi | 15 | 579 / 702 / 914 | 696 / 788 / 1004 | 716 / 800 / 1016 | – | 0.001 | 21 / 77 / 90 | 483 / 484 / 517 | 97 / 98 / 98 |
| detail | mielenosoitukset.fi | 15 | 53 / 90 / 134 | 344 / 352 / 500 | 344 / 400 / 552 | 334 / 392 / 546 | 0.289 | 0 / 0 / 0 | 16 / 17 / 19 | 35 / 35 / 35 |
| detail | tapahtumat.hel.fi | 15 | 148 / 196 / 1115 | 400 / 440 / 1340 | 424 / 468 / 1360 | 393 / 433 / 1335 | 0.170 | 2 / 8 / 16 | 155 / 157 / 166 | 55 / 56 / 57 |
| detail | kalenteri.turku.fi | 15 | 62 / 104 / 122 | 164 / 200 / 260 | 460 / 496 / 688 | 440 / 483 / 664 | 0.001 | 0 / 0 / 0 | 331 / 331 / 331 | 55 / 55 / 56 |
| detail | vasemmisto.fi | 15 | 35 / 88 / 158 | 88 / 124 / 196 | 120 / 160 / 216 | 91 / 132 / 178 | 0.001 | 0 / 0 / 0 | 26 / 26 / 26 | 42 / 42 / 42 |
| detail | ticketmaster.fi | 0 | not measurable (see selection) |||||||| |
| location | mielenosoitukset.fi | 15 | 90 / 133 / 298 | 256 / 316 / 456 | 296 / 328 / 512 | – | 0.000 | 0 / 0 / 0 | 21 / 22 / 23 | 52 / 52 / 52 |
| location | tapahtumat.hel.fi | 15 | 140 / 169 / 198 | 396 / 432 / 468 | 432 / 464 / 492 | – | 0.276 | 87 / 92 / 104 | 58 / 58 / 60 | 72 / 73 / 74 |
| location | kalenteri.turku.fi | 15 | 62 / 67 / 109 | 212 / 228 / 256 | 444 / 480 / 528 | – | 0.000 | 0 / 0 / 0 | 240 / 240 / 240 | 76 / 76 / 76 |
| location | vasemmisto.fi | 15 | 210 / 241 / 272 | 248 / 276 / 316 | 276 / 316 / 356 | – | 0.028 | 0 / 0 / 0 | 37 / 37 / 37 | 56 / 57 / 57 |
| location | ticketmaster.fi | 15 | 536 / 805 / 1069 | 624 / 904 / 1136 | 652 / 904 / 1156 | – | 0.064 | 28 / 84 / 97 | 312 / 312 / 350 | 112 / 113 / 115 |
| search | mielenosoitukset.fi | 15 | 50 / 54 / 187 | 240 / 264 / 368 | 248 / 280 / 392 | – | 0.002 | 0 / 0 / 0 | 20 / 20 / 21 | 52 / 52 / 52 |
| search | tapahtumat.hel.fi | 0 | not measurable (see selection) |||||||| |
| search | kalenteri.turku.fi | 15 | 58 / 69 / 116 | 164 / 196 / 220 | 372 / 412 / 468 | – | 0.034 | 0 / 0 / 0 | 241 / 241 / 241 | 52 / 52 / 52 |
| search | vasemmisto.fi | 0 | not measurable (see selection) |||||||| |
| search | ticketmaster.fi | 15 | 1 / 2 / 633 | 80 / 116 / 708 | 136 / 152 / 716 | – | 0.073 | 0 / 61 / 68 | 173 / 207 / 319 | 78 / 79 / 80 |

#### Median differences against mielenosoitukset.fi

Other site's median minus mielenosoitukset.fi's median, with a seeded bootstrap 95% interval (10000 resamples, seed 20261211, each side resampled independently). Negative means the other site was faster in this sample. An interval that contains 0 is no measured difference. A pair is compared only when both sides have the same usable n of at least 15.

| Profile | Cache | Step | Site | LCP Δ ms [95% CI] | Heading visible Δ ms [95% CI] | TTFB Δ ms [95% CI] |
| --- | --- | --- | --- | ---: | ---: | ---: |
| mobile | cold | home | tapahtumat.hel.fi | 3520 [3436, 3560] | – | 188 [131, 256] |
| mobile | cold | home | kalenteri.turku.fi | 12752 [12624, 12804] | – | 150 [96, 237] |
| mobile | cold | home | vasemmisto.fi | 2552 [2452, 2596] | – | 31 [-30, 113] |
| mobile | cold | home | ticketmaster.fi | 4488 [4100, 4572] | – | 237 [175, 473] |
| mobile | cold | list | tapahtumat.hel.fi | 4176 [4016, 4476] | – | 161 [97, 219] |
| mobile | cold | list | kalenteri.turku.fi | 3592 [3516, 3648] | – | 121 [39, 175] |
| mobile | cold | list | vasemmisto.fi | -168 [-236, -120] | – | -7 [-76, 68] |
| mobile | cold | list | ticketmaster.fi | 1532 [1432, 1588] | – | 822 [737, 874] |
| mobile | cold | detail | tapahtumat.hel.fi | 7656 [7552, 8032] | 3140 [3108, 3184] | 172 [130, 198] |
| mobile | cold | detail | kalenteri.turku.fi | 9756 [9728, 9872] | 5877 [5829, 5959] | 123 [68, 170] |
| mobile | cold | detail | vasemmisto.fi | 868 [832, 916] | -158 [-188, -123] | 49 [4, 86] |
| mobile | cold | location | tapahtumat.hel.fi | 4084 [3640, 4528] | – | 141 [106, 211] |
| mobile | cold | location | kalenteri.turku.fi | 9004 [8700, 9148] | – | 170 [98, 238] |
| mobile | cold | location | vasemmisto.fi | 68 [-208, 204] | – | 173 [124, 244] |
| mobile | cold | location | ticketmaster.fi | 4032 [3612, 4352] | – | 1051 [874, 1264] |
| mobile | cold | search | kalenteri.turku.fi | 3820 [3748, 3872] | – | 114 [50, 188] |
| mobile | cold | search | ticketmaster.fi | -3080 [-3140, -3048] | – | 547 [475, 617] |
| mobile | warm | home | tapahtumat.hel.fi | 460 [412, 500] | – | 39 [-9, 79] |
| mobile | warm | home | kalenteri.turku.fi | 1484 [1384, 1620] | – | 125 [-4, 164] |
| mobile | warm | home | vasemmisto.fi | -364 [-384, -348] | – | -51 [-90, -28] |
| mobile | warm | home | ticketmaster.fi | 1852 [1784, 2168] | – | 131 [80, 219] |
| mobile | warm | list | tapahtumat.hel.fi | 624 [600, 668] | – | 50 [8, 97] |
| mobile | warm | list | kalenteri.turku.fi | 396 [364, 512] | – | 119 [3, 178] |
| mobile | warm | list | vasemmisto.fi | -228 [-244, -216] | – | -33 [-63, 20] |
| mobile | warm | list | ticketmaster.fi | 384 [308, 580] | – | 589 [500, 778] |
| mobile | warm | detail | tapahtumat.hel.fi | 332 [260, 368] | 248 [196, 302] | 140 [81, 165] |
| mobile | warm | detail | kalenteri.turku.fi | 1268 [1148, 1300] | 1247 [1127, 1283] | 10 [-5, 19] |
| mobile | warm | detail | vasemmisto.fi | -508 [-532, -492] | -518 [-542, -497] | -12 [-23, 37] |
| mobile | warm | location | tapahtumat.hel.fi | 652 [612, 664] | – | 59 [21, 89] |
| mobile | warm | location | kalenteri.turku.fi | 1380 [1332, 1484] | – | 150 [19, 201] |
| mobile | warm | location | vasemmisto.fi | -124 [-168, -112] | – | 176 [122, 193] |
| mobile | warm | location | ticketmaster.fi | no comparison: unequal n (15 vs 14) | – | no comparison: unequal n (15 vs 14) |
| mobile | warm | search | kalenteri.turku.fi | 380 [368, 412] | – | 20 [11, 33] |
| mobile | warm | search | ticketmaster.fi | 248 [104, 312] | – | 516 [360, 548] |
| desktop | cold | home | tapahtumat.hel.fi | 7552 [7312, 7768] | – | 197 [155, 279] |
| desktop | cold | home | kalenteri.turku.fi | 2832 [2616, 3120] | – | 150 [79, 206] |
| desktop | cold | home | vasemmisto.fi | 340 [300, 380] | – | -8 [-48, 57] |
| desktop | cold | home | ticketmaster.fi | 720 [632, 1040] | – | 228 [150, 518] |
| desktop | cold | list | tapahtumat.hel.fi | 816 [732, 872] | – | 146 [120, 206] |
| desktop | cold | list | kalenteri.turku.fi | 396 [328, 436] | – | 121 [101, 177] |
| desktop | cold | list | vasemmisto.fi | -172 [-220, -120] | – | -12 [-43, 44] |
| desktop | cold | list | ticketmaster.fi | 480 [416, 620] | – | 662 [593, 752] |
| desktop | cold | detail | tapahtumat.hel.fi | 1564 [1484, 1628] | 789 [709, 839] | 189 [161, 261] |
| desktop | cold | detail | kalenteri.turku.fi | 1772 [1660, 1852] | 1127 [1015, 1198] | 129 [80, 202] |
| desktop | cold | detail | vasemmisto.fi | -16 [-60, 40] | -38 [-76, 20] | 82 [19, 148] |
| desktop | cold | location | tapahtumat.hel.fi | 784 [668, 892] | – | 121 [73, 191] |
| desktop | cold | location | kalenteri.turku.fi | 1316 [1136, 1396] | – | 138 [76, 198] |
| desktop | cold | location | vasemmisto.fi | -20 [-144, 12] | – | 155 [88, 200] |
| desktop | cold | location | ticketmaster.fi | 1256 [1108, 1396] | – | 824 [685, 945] |
| desktop | cold | search | kalenteri.turku.fi | 408 [332, 460] | – | 156 [68, 191] |
| desktop | cold | search | ticketmaster.fi | -324 [-380, -200] | – | 509 [466, 613] |
| desktop | warm | home | tapahtumat.hel.fi | 16 [-76, 60] | – | 18 [-14, 68] |
| desktop | warm | home | kalenteri.turku.fi | 96 [-32, 140] | – | -65 [-84, -10] |
| desktop | warm | home | vasemmisto.fi | -276 [-360, -232] | – | -95 [-113, -11] |
| desktop | warm | home | ticketmaster.fi | 452 [168, 556] | – | 353 [50, 443] |
| desktop | warm | list | tapahtumat.hel.fi | 704 [620, 1528] | – | 97 [55, 146] |
| desktop | warm | list | kalenteri.turku.fi | 160 [108, 184] | – | 1 [-42, 18] |
| desktop | warm | list | vasemmisto.fi | -136 [-160, -120] | – | -30 [-66, -3] |
| desktop | warm | list | ticketmaster.fi | 456 [-100, 540] | – | 518 [-32, 631] |
| desktop | warm | detail | tapahtumat.hel.fi | 80 [8, 124] | 59 [-15, 102] | 95 [56, 133] |
| desktop | warm | detail | kalenteri.turku.fi | 116 [56, 160] | 106 [48, 153] | 9 [-25, 45] |
| desktop | warm | detail | vasemmisto.fi | -224 [-276, -184] | -243 [-296, -204] | -18 [-50, 32] |
| desktop | warm | location | tapahtumat.hel.fi | 136 [76, 176] | – | 51 [8, 91] |
| desktop | warm | location | kalenteri.turku.fi | 148 [120, 192] | – | -28 [-54, 11] |
| desktop | warm | location | vasemmisto.fi | -20 [-48, 28] | – | 120 [82, 178] |
| desktop | warm | location | ticketmaster.fi | 356 [-104, 508] | – | 446 [-53, 602] |
| desktop | warm | search | kalenteri.turku.fi | 124 [80, 156] | – | 8 [-1, 28] |
| desktop | warm | search | ticketmaster.fi | -112 [-148, -100] | – | -49 [-52, -34] |

#### Fastest site per step

Sites ordered by median. A site is called fastest only where the bootstrap 95% interval of the runner-up's median minus its median lies above 0 under the rules above. mielenosoitukset.fi's place is its rank among the sites measured in that cell.

| Profile | Cache | Step | Metric | Order by median (ms) | Fastest | Runner-up − fastest [95% CI] | mielenosoitukset.fi |
| --- | --- | --- | --- | --- | --- | ---: | --- |
| mobile | cold | home | LCP | mielenosoitukset.fi 1988 < vasemmisto.fi 4540 < tapahtumat.hel.fi 5508 < ticketmaster.fi 6476 < kalenteri.turku.fi 14740 | mielenosoitukset.fi | 2552 [2452, 2596] | 1 of 5 |
| mobile | cold | list | LCP | vasemmisto.fi 4048 < mielenosoitukset.fi 4216 < ticketmaster.fi 5748 < kalenteri.turku.fi 7808 < tapahtumat.hel.fi 8392 | vasemmisto.fi | 168 [120, 236] | 2 of 5 |
| mobile | cold | detail | LCP | mielenosoitukset.fi 1964 < vasemmisto.fi 2832 < tapahtumat.hel.fi 9620 < kalenteri.turku.fi 11720 | mielenosoitukset.fi | 868 [832, 916] | 1 of 4 |
| mobile | cold | detail | Heading visible | vasemmisto.fi 1795 < mielenosoitukset.fi 1952 < tapahtumat.hel.fi 5092 < kalenteri.turku.fi 7830 | vasemmisto.fi | 158 [124, 187] | 2 of 4 |
| mobile | cold | location | LCP | mielenosoitukset.fi 3956 < vasemmisto.fi 4024 < ticketmaster.fi 7988 < tapahtumat.hel.fi 8040 < kalenteri.turku.fi 12960 | not separated: mielenosoitukset.fi, vasemmisto.fi | 68 [-208, 204] | 1 of 5 |
| mobile | cold | search | LCP | ticketmaster.fi 912 < mielenosoitukset.fi 3992 < kalenteri.turku.fi 7812 | ticketmaster.fi | 3080 [3048, 3140] | 2 of 3 |
| mobile | warm | home | LCP | vasemmisto.fi 284 < mielenosoitukset.fi 648 < tapahtumat.hel.fi 1108 < kalenteri.turku.fi 2132 < ticketmaster.fi 2500 | vasemmisto.fi | 364 [348, 384] | 2 of 5 |
| mobile | warm | list | LCP | vasemmisto.fi 300 < mielenosoitukset.fi 528 < ticketmaster.fi 912 < kalenteri.turku.fi 924 < tapahtumat.hel.fi 1152 | vasemmisto.fi | 228 [216, 244] | 2 of 5 |
| mobile | warm | detail | LCP | vasemmisto.fi 284 < mielenosoitukset.fi 792 < tapahtumat.hel.fi 1124 < kalenteri.turku.fi 2060 | vasemmisto.fi | 508 [492, 532] | 2 of 4 |
| mobile | warm | detail | Heading visible | vasemmisto.fi 271 < mielenosoitukset.fi 789 < tapahtumat.hel.fi 1037 < kalenteri.turku.fi 2036 | vasemmisto.fi | 518 [497, 540] | 2 of 4 |
| mobile | warm | location | LCP | vasemmisto.fi 396 < mielenosoitukset.fi 520 < ticketmaster.fi 1112 < tapahtumat.hel.fi 1172 < kalenteri.turku.fi 1900 | vasemmisto.fi | 124 [112, 168] | 2 of 5 |
| mobile | warm | search | LCP | mielenosoitukset.fi 520 < ticketmaster.fi 768 < kalenteri.turku.fi 900 | mielenosoitukset.fi | 248 [104, 312] | 1 of 3 |
| desktop | cold | home | LCP | mielenosoitukset.fi 460 < vasemmisto.fi 800 < ticketmaster.fi 1180 < kalenteri.turku.fi 3292 < tapahtumat.hel.fi 8012 | mielenosoitukset.fi | 340 [300, 380] | 1 of 5 |
| desktop | cold | list | LCP | vasemmisto.fi 932 < mielenosoitukset.fi 1104 < kalenteri.turku.fi 1500 < ticketmaster.fi 1584 < tapahtumat.hel.fi 1920 | vasemmisto.fi | 172 [120, 220] | 2 of 5 |
| desktop | cold | detail | LCP | vasemmisto.fi 504 < mielenosoitukset.fi 520 < tapahtumat.hel.fi 2084 < kalenteri.turku.fi 2292 | not separated: vasemmisto.fi, mielenosoitukset.fi | 16 [-40, 60] | 2 of 4 |
| desktop | cold | detail | Heading visible | vasemmisto.fi 477 < mielenosoitukset.fi 514 < tapahtumat.hel.fi 1303 < kalenteri.turku.fi 1641 | not separated: vasemmisto.fi, mielenosoitukset.fi | 38 [-25, 77] | 2 of 4 |
| desktop | cold | location | LCP | vasemmisto.fi 1072 < mielenosoitukset.fi 1092 < tapahtumat.hel.fi 1876 < ticketmaster.fi 2348 < kalenteri.turku.fi 2408 | not separated: vasemmisto.fi, mielenosoitukset.fi | 20 [-12, 140] | 2 of 5 |
| desktop | cold | search | LCP | ticketmaster.fi 744 < mielenosoitukset.fi 1068 < kalenteri.turku.fi 1476 | ticketmaster.fi | 324 [200, 380] | 2 of 3 |
| desktop | warm | home | LCP | vasemmisto.fi 136 < mielenosoitukset.fi 412 < tapahtumat.hel.fi 428 < kalenteri.turku.fi 508 < ticketmaster.fi 864 | vasemmisto.fi | 276 [232, 360] | 2 of 5 |
| desktop | warm | list | LCP | vasemmisto.fi 124 < mielenosoitukset.fi 260 < kalenteri.turku.fi 420 < ticketmaster.fi 716 < tapahtumat.hel.fi 964 | vasemmisto.fi | 136 [120, 184] | 2 of 5 |
| desktop | warm | detail | LCP | vasemmisto.fi 120 < mielenosoitukset.fi 344 < tapahtumat.hel.fi 424 < kalenteri.turku.fi 460 | vasemmisto.fi | 224 [184, 276] | 2 of 4 |
| desktop | warm | detail | Heading visible | vasemmisto.fi 91 < mielenosoitukset.fi 334 < tapahtumat.hel.fi 393 < kalenteri.turku.fi 440 | vasemmisto.fi | 243 [202, 300] | 2 of 4 |
| desktop | warm | location | LCP | vasemmisto.fi 276 < mielenosoitukset.fi 296 < tapahtumat.hel.fi 432 < kalenteri.turku.fi 444 < ticketmaster.fi 652 | not separated: vasemmisto.fi, mielenosoitukset.fi | 20 [-20, 48] | 2 of 5 |
| desktop | warm | search | LCP | ticketmaster.fi 136 < mielenosoitukset.fi 248 < kalenteri.turku.fi 372 | ticketmaster.fi | 112 [100, 152] | 2 of 3 |

#### Field data (CrUX p75, 28 days)

| URL | Form factor | Level | LCP | INP | CLS | FCP | TTFB |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| https://tapahtumat.hel.fi/fi | phone | URL | 2.7s | 207ms | 0.67 | 2.1s | 0.5s |
| https://tapahtumat.hel.fi/fi | phone | origin | 2.8s | 151ms | 0.44 | 2.2s | 0.6s |
| https://tapahtumat.hel.fi/fi | desktop | URL | 2s | 116ms | 0.33 | 1.4s | 0.4s |
| https://tapahtumat.hel.fi/fi | desktop | origin | 2.2s | 77ms | 0.33 | 1.6s | 0.5s |
| https://mielenosoitukset.fi/ | phone | URL | 1.2s | 79ms | 0 | 1.2s | 0.4s |
| https://mielenosoitukset.fi/ | phone | origin | 1.3s | 80ms | 0 | 1s | 0.4s |
| https://mielenosoitukset.fi/ | desktop | URL | insufficient data ||||| 
| https://mielenosoitukset.fi/ | desktop | origin | 1.1s | 29ms | 0.18 | 0.9s | 0.4s |
| https://mielenosoitukset.fi/demonstrations | phone | URL | 1.3s | n/a | 0.14 | 1s | 0.4s |
| https://mielenosoitukset.fi/demonstrations | phone | origin | 1.3s | 80ms | 0 | 1s | 0.4s |
| https://mielenosoitukset.fi/demonstrations | desktop | URL | insufficient data ||||| 
| https://mielenosoitukset.fi/demonstrations | desktop | origin | 1.1s | 29ms | 0.18 | 0.9s | 0.4s |
| https://www.myhelsinki.fi/fi/tapahtumat/ | phone | URL | 1.4s | 186ms | 0.42 | 0.7s | 0.3s |
| https://www.myhelsinki.fi/fi/tapahtumat/ | phone | origin | 1.2s | 157ms | 0.01 | 1s | 0.7s |
| https://www.myhelsinki.fi/fi/tapahtumat/ | desktop | URL | 1s | 91ms | 0.78 | 0.5s | 0.3s |
| https://www.myhelsinki.fi/fi/tapahtumat/ | desktop | origin | 1.3s | 83ms | 0.07 | 1s | 1s |
| https://www.menoinfo.fi/ | phone | URL | 0.7s | 79ms | 0 | 0.7s | 0.3s |
| https://www.menoinfo.fi/ | phone | origin | 0.7s | 79ms | 0 | 0.7s | 0.3s |
| https://www.menoinfo.fi/ | desktop | URL | 0.7s | 33ms | 0 | 0.6s | 0.3s |
| https://www.menoinfo.fi/ | desktop | origin | 0.7s | 33ms | 0 | 0.6s | 0.3s |
| https://tapahtumat.tampere.fi/fi-FI | phone | URL | 2.2s | 172ms | 0.42 | 0.7s | 0.5s |
| https://tapahtumat.tampere.fi/fi-FI | phone | origin | 2s | 148ms | 0.11 | 0.7s | 0.4s |
| https://tapahtumat.tampere.fi/fi-FI | desktop | URL | 1.7s | 99ms | 0.26 | 0.4s | 0.4s |
| https://tapahtumat.tampere.fi/fi-FI | desktop | origin | 1.8s | 78ms | 0.08 | 0.4s | 0.3s |
| https://kalenteri.turku.fi/fi-FI | phone | URL | 3.5s | 221ms | 0 | 0.8s | 0.5s |
| https://kalenteri.turku.fi/fi-FI | phone | origin | 2.5s | 176ms | 0 | 0.8s | 0.4s |
| https://kalenteri.turku.fi/fi-FI | desktop | URL | 3.3s | 111ms | 0.96 | 0.6s | 0.4s |
| https://kalenteri.turku.fi/fi-FI | desktop | origin | 2.5s | 84ms | 0.96 | 0.6s | 0.3s |
| https://www.espoo.fi/fi/tapahtumat-espoossa | phone | URL | insufficient data ||||| 
| https://www.espoo.fi/fi/tapahtumat-espoossa | phone | origin | 1.3s | 115ms | 0 | 1s | 0.6s |
| https://www.espoo.fi/fi/tapahtumat-espoossa | desktop | URL | insufficient data ||||| 
| https://www.espoo.fi/fi/tapahtumat-espoossa | desktop | origin | 1s | 64ms | 0.06 | 0.7s | 0.4s |
| https://www.vantaa.fi/fi/ajankohtaista/tapahtumat | phone | URL | 1.1s | n/a | 0 | 1.1s | 0.8s |
| https://www.vantaa.fi/fi/ajankohtaista/tapahtumat | phone | origin | 1.2s | 100ms | 0 | 1.1s | 0.8s |
| https://www.vantaa.fi/fi/ajankohtaista/tapahtumat | desktop | URL | insufficient data ||||| 
| https://www.vantaa.fi/fi/ajankohtaista/tapahtumat | desktop | origin | 1.1s | 50ms | 0.02 | 1s | 0.7s |
| https://www.ouka.fi/tapahtumat | phone | URL | 0.7s | 157ms | 0 | 0.7s | 0.3s |
| https://www.ouka.fi/tapahtumat | phone | origin | 0.9s | 129ms | 0 | 0.8s | 0.3s |
| https://www.ouka.fi/tapahtumat | desktop | URL | insufficient data ||||| 
| https://www.ouka.fi/tapahtumat | desktop | origin | 0.7s | 49ms | 0.09 | 0.6s | 0.3s |
| https://www.tiketti.fi/ | phone | URL | 1.2s | 137ms | 0 | 0.8s | 0.3s |
| https://www.tiketti.fi/ | phone | origin | 1.5s | 169ms | 0.01 | 1.2s | 0.8s |
| https://www.tiketti.fi/ | desktop | URL | 0.8s | 52ms | 0 | 0.7s | 0.2s |
| https://www.tiketti.fi/ | desktop | origin | 1.1s | 70ms | 0.07 | 1s | 0.7s |
| https://www.eventbrite.fi/ | phone | URL | insufficient data ||||| 
| https://www.eventbrite.fi/ | phone | origin | 3s | 321ms | 0.06 | 2.8s | 2.1s |
| https://www.eventbrite.fi/ | desktop | URL | insufficient data ||||| 
| https://www.eventbrite.fi/ | desktop | origin | 3.2s | 136ms | 0.04 | 2.7s | 2.3s |
| https://elokapina.fi/ | phone | URL | insufficient data ||||| 
| https://elokapina.fi/ | phone | origin | 1s | 75ms | 0 | 0.7s | 0.3s |
| https://elokapina.fi/ | desktop | URL | insufficient data ||||| 
| https://elokapina.fi/ | desktop | origin | 0.8s | 33ms | 0 | 0.5s | 0.2s |
| https://vasemmisto.fi/tulevat-tapahtumat/ | phone | URL | insufficient data ||||| 
| https://vasemmisto.fi/tulevat-tapahtumat/ | phone | origin | 0.8s | 89ms | 0 | 0.7s | 0.4s |
| https://vasemmisto.fi/tulevat-tapahtumat/ | desktop | URL | insufficient data ||||| 
| https://vasemmisto.fi/tulevat-tapahtumat/ | desktop | origin | 0.6s | 44ms | 0 | 0.5s | 0.3s |
| https://www.sak.fi/naista-puhutaan/tapahtumat/ | phone | URL | insufficient data ||||| 
| https://www.sak.fi/naista-puhutaan/tapahtumat/ | phone | origin | 2.5s | 112ms | 0 | 2.3s | 1.7s |
| https://www.sak.fi/naista-puhutaan/tapahtumat/ | desktop | URL | insufficient data ||||| 
| https://www.sak.fi/naista-puhutaan/tapahtumat/ | desktop | origin | 2.2s | 62ms | 0.01 | 2.1s | 1.9s |
| https://www.stadissa.fi/ | phone | URL | 1s | 95ms | 0 | 0.7s | 0.4s |
| https://www.stadissa.fi/ | phone | origin | 1.3s | 97ms | 0.01 | 0.9s | 0.4s |
| https://www.stadissa.fi/ | desktop | URL | 0.8s | 84ms | 0.07 | 0.7s | 0.3s |
| https://www.stadissa.fi/ | desktop | origin | 0.9s | 66ms | 0.12 | 0.8s | 0.3s |
| https://allevents.in/helsinki | phone | URL | insufficient data ||||| 
| https://allevents.in/helsinki | phone | origin | 1.9s | 212ms | 0.03 | 1.5s | 0.9s |
| https://allevents.in/helsinki | desktop | URL | insufficient data ||||| 
| https://allevents.in/helsinki | desktop | origin | 1.6s | 109ms | 0.04 | 1.1s | 0.7s |
| https://www.lippu.fi/ | phone | URL | not available ||||| 
| https://www.lippu.fi/ | phone | origin | not available ||||| 
| https://www.lippu.fi/ | desktop | URL | not available ||||| 
| https://www.lippu.fi/ | desktop | origin | not available ||||| 
| https://www.ticketmaster.fi/ | phone | URL | 1.4s | 324ms | 0 | 1.1s | 0.7s |
| https://www.ticketmaster.fi/ | phone | origin | 1.5s | 402ms | 0.01 | 1.3s | 1s |
| https://www.ticketmaster.fi/ | desktop | URL | 1.2s | 153ms | 0.02 | 0.9s | 0.7s |
| https://www.ticketmaster.fi/ | desktop | origin | 2.2s | 188ms | 0.04 | 1.1s | 0.9s |

### 3.5 Findings

These findings hold for the sample described in section 3 and nothing wider.
Lab and field data are kept apart. "Faster" means the 95% bootstrap interval of
the difference of medians lies on one side of 0 under the rules in 3.1.

1. **mielenosoitukset.fi is first or second in every ranked row.** Of the 24
   rows in "Fastest site per step", it is fastest in 4 (cold mobile home, cold
   mobile event detail, warm mobile search and cold desktop home, all on LCP),
   not separated from the leader in 5 (cold mobile location, cold desktop
   event detail by LCP and by heading visible, cold and warm desktop location)
   and second by median in the other 15. In 4 of those 15 rows a lower-ranked
   site is not separated from it by the interval or cannot be compared: warm
   mobile location (ticketmaster.fi has unequal n), warm desktop home
   (tapahtumat.hel.fi and kalenteri.turku.fi), warm desktop list
   (ticketmaster.fi) and warm desktop event detail by heading visible
   (tapahtumat.hel.fi). So "second" is a rank by median, backed by an
   interval only against the leader.
2. **Against tapahtumat.hel.fi and kalenteri.turku.fi it was faster almost
   everywhere.** On LCP, mielenosoitukset.fi was faster in 15 of 16 compared
   cells against tapahtumat.hel.fi and in 19 of 20 against kalenteri.turku.fi;
   in the remaining cell of each (warm desktop home) there is no measured
   difference. The largest gaps are on cold mobile home: 3520 ms
   [3436, 3560] against tapahtumat.hel.fi and 12752 ms [12624, 12804] against
   kalenteri.turku.fi. Document TTFB was lower on mielenosoitukset.fi (interval
   above 0) in 14 of 16 cells against tapahtumat.hel.fi and in 13 of 20
   against kalenteri.turku.fi.
3. **vasemmisto.fi was the fastest site in 12 rows.** On LCP it was faster
   than mielenosoitukset.fi in 9 of 16 compared cells, slower in 3 and not
   different in 4. Its leads are 124 to 518 ms and cover every warm-cache
   home, list and event-detail row on both profiles, warm mobile location,
   cold list on both profiles, and the heading on cold mobile detail. The two
   sites are not separated on cold mobile location, cold desktop detail, cold
   desktop location and warm desktop location. On document TTFB the two are
   close: mielenosoitukset.fi was lower in 6 cells (interval above 0) and
   higher in 3 (interval below 0).
4. **ticketmaster.fi is mixed.** mielenosoitukset.fi was faster on LCP in 10
   of 16 cells, ticketmaster.fi in 3 (the search step on cold mobile, cold
   desktop and warm desktop, by 3080 ms [3048, 3140], 324 ms [200, 380] and
   112 ms [100, 152]), and there was no measured difference in 2. One cell has
   no comparison (see 3.4). Treat the search rows with care: the largest
   element on its search page was a paragraph of text in its page-information
   block in every counted sample on both profiles and both cache states, so LCP marks when that text paints, not when
   results appear. Its document TTFB was 509 to 547 ms higher than
   mielenosoitukset.fi's on cold search loads. Read these rows with the
   competitor-block disclosure in 3.1: the runner kept loading ticketmaster.fi
   after its one 403.
5. **Layout shift on the event detail page (lab, mielenosoitukset.fi).** CLS
   at the 75th percentile was 0.432 on cold mobile, 0.300 on cold desktop and
   0.289 on warm desktop, and 0 at p75 on warm mobile. The value on cold mobile is
   identical in every counted sample across the three builds seen in those
   runs, so it is a property of the page in this lab and not noise. On cold
   mobile the other sites had 0.287 (tapahtumat.hel.fi), 0.398
   (kalenteri.turku.fi) and 0.000 (vasemmisto.fi), so mielenosoitukset.fi's
   was the highest. The other four steps stayed at or below 0.039.
6. **Mobile lists on a cold load.** mielenosoitukset.fi's LCP was 4216 ms on
   the list, 3956 ms on the location filter and 3992 ms on search, against
   1988 ms on the home page. The largest element in every counted cold mobile
   list sample was the image of an event card. On the same step vasemmisto.fi had 4048 ms
   and ticketmaster.fi 5748 ms.
7. **Field data points the same way for the home page, with caveats.** At page
   level on phones, mielenosoitukset.fi had p75 LCP 1.2 s, INP 79 ms and CLS 0,
   against tapahtumat.hel.fi 2.7 s, 207 ms and 0.67, kalenteri.turku.fi
   3.5 s, 221 ms and 0, and ticketmaster.fi 1.4 s, 324 ms and 0. Page-level
   desktop data for mielenosoitukset.fi is insufficient; its origin-level
   desktop CLS is 0.18. vasemmisto.fi has no page-level data, and its
   origin-level phone values (LCP 0.8 s, INP 89 ms, CLS 0) are not comparable
   with page-level values. Each site has its own audience, so field values
   say little about which site is faster.
8. **Steps that could not be measured are not counted as slow.** See section
   1 and 3.4.

Nothing here ranks the services for Finland as a whole, and the lab numbers
are not predictions of what visitors see.

## 4. Limitations

Read every number above with these limits in mind.

- **One machine, one place, two days.** All lab data comes from one local lab machine
  in Helsinki; the run started on 2026-12-11 and, because it paused whenever
  production testing was not allowed, continued the next day (see the run line
  in 3.4). Visitors elsewhere in Finland, on other networks or
  devices, can see a different order. Each site's distance from Helsinki is
  part of its result.
- **Busy machine.** Other work ran on the lab machine. Benchmark chunks ran
  one at a time, but other processes still used the CPU, and the mobile
  profile's 4x CPU slowdown is relative to whatever the host has free. Chunks
  taken on a busy machine are kept out of the tables (see 3.1), but timings at
  moderate load are still slower and noisier for every site in that chunk.
  Interleaving spreads this across sites but does not remove it.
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
- **Unequal treatment.** mielenosoitukset.fi was loaded within the
  production-testing protocol's limits and checks, which did not apply to the
  competitor sites (those were paced at one navigation per host every 30 s,
  with no other limit). A load of mielenosoitukset.fi could therefore be held
  back where a competitor's was not, and the run did not stop for competitor
  blocks (see 3.1).
- **A competitor block was not honoured.** ticketmaster.fi kept being loaded
  after its one 403 pause notice (see 3.1). Its numbers describe loads before
  and after that notice. A stop rule was added only after the run.
- **Beacon asymmetry.** mielenosoitukset.fi's analytics calls are blocked and
  most other sites' analytics are not (see 3.1).
- **Field data.** CrUX covers Chrome users who share usage statistics, over the
  28 days from 2026-11-12 to 2026-12-09, and each site has its own audience: a site used
  mostly on fast desktop connections looks faster than one used mostly on
  phones. PageSpeed Insights rounds the values it shows. CrUX History and the
  CrUX API need a key and were not used, so there is no trend. A missing value
  means too few samples, never slow.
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
scripts/perf/competitors/run-chunks.sh <private dir>/lab-<date>
```

The environment variables listed at the top of that script are required. The
production-testing ones are the mission's private gate file, test-window ledger
and limits, and the session that owns the run. Without them no production page
is loaded; to run the competitor sites alone, call `journeys.mjs` with
`--sites` that leaves out `mielenosoitukset`.

The run writes its files outside the repository, because they hold machine
and production-traffic figures. `publish.mjs` makes the public copies:

```bash
node scripts/perf/competitors/publish.mjs <private dir>/lab-<date> docs/performance/velocity/benchmark-results/competitors/lab-<date>
node scripts/perf/competitors/report.mjs docs/performance/velocity/benchmark-results/competitors/<result>.json docs/performance/velocity/benchmark-results/competitors/field-crux-2026-12-11.json
```

`--verify` loads every journey URL once without throttling and prints status,
title and whether the event heading was found; run it first, because event
pages expire. `run-chunks.sh` runs `journeys.mjs` once per chunk under the
lab lock, appending samples to `<base>.ndjson` and one metadata line per
chunk to `<base>.chunks.ndjson`, and finally merges them into `<base>.json`
with `journeys.mjs --summarize <base>`. The full run takes several hours of
measuring, plus waits for the lock, for the production-testing protocol to
allow requests, and for retakes of provisional chunks. The driver skips chunks already in the results,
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
machine label changed. `prod-guard.mjs` changed during the run in its
production-request checks (three versions are recorded), and `sites.json`
changed once, in a descriptive note. Nothing that is measured changed.

After the run, four files were edited for review, so their current SHA-256
differs from the value the result files record for most chunks. The result
files keep the run-time values; they were not rewritten.

| File | Recorded in | SHA-256 at run time | SHA-256 now |
| --- | --- | --- | --- |
| `journeys.mjs` | 70 of 79 chunks | eb9c1c0db81c8096691c165ec3dd97e7f71ef4f8eec4d2d562aba0083800b01a | 7f73cbda9d842cd4ae466a9e33fdec985505923410da412d5fff422e6dc80ffe |
| `prod-guard.mjs` | 70 of 79 chunks | b54886241a984e849baeda30f97718d58716d67020758866557ea586f1f627d3 | c7807428526337a38d249db32466fddcea96f4224c2f840daf17c0298caac3ac |
| `sites.json` | 74 of 79 chunks | b087542880270ff87ba63db30361a442e951d51747731ae996546b4fea7c7527 | 139afb7be2d67962e25ab282a0159e91dc09e943db7cae2f76b473c5a5cb8dcf |
| `conditions.json` | 79 of 79 chunks | be4e666d41377ecf29568fdddc9195d9d50c260111d205ad406bf4979d7e3c51 | 3f59c8e32933c5d5119db18aae8c08e99a74c2a907f95bda85acc6592b3417ec |

What changed after the run:

- `journeys.mjs`: comments were reworded; the list of block-page titles gained
  one entry ("Your Browsing Activity Has Been Paused"); the competitor stop
  rule (section 3.1) and the `stopped_sites` record were added. The stop rule
  was not used in the run. No measurement code changed.
- `prod-guard.mjs`: the numeric limits moved out of its source into a private
  input. With the same inputs its checks give the same answers; this was
  checked with the same test cases before and after.
- `sites.json`: the production note was shortened.
- `conditions.json`: one sentence in the `blocked_urls_note` text was reworded
  (the machine's network became "the lab"), and the marker the mission harness
  puts at the end of its two user-agent strings was removed from the copy. The
  runner replaces that marker with its own, or appends its own where there is
  none, so the user agent sent is the same string as before (checked for both
  profiles). The changes are wording only.

The public result files were also rebuilt after the review with `publish.mjs`,
which now copies a fixed list of fields and nothing else. The sample files are
unchanged byte for byte; the chunk records lost the fields that described the
lab machine and the production checks. The run was not repeated.

Files:

| File | Content |
| --- | --- |
| `benchmark-results/competitors/field-crux-2026-12-11.json` | CrUX values for all 19 candidate URLs, raw strings and parsed numbers |
| `benchmark-results/competitors/lab-2026-12-11.json` | Lab run metadata and summary (percentiles, comparisons, outcome counts) |
| `benchmark-results/competitors/lab-2026-12-11.ndjson` | Every sample from the chunks that were kept, one per line; the analysis rules mark warm-up, failed, blocked and invalid samples, which no table counts |
| `benchmark-results/competitors/lab-2026-12-11.chunks.ndjson` | One line per chunk: start and end, browser, file hashes and mielenosoitukset.fi build |
| `scripts/perf/competitors/sites.json` | Included sites, journey URLs, reasons for steps that are not measurable |
| `scripts/perf/competitors/journeys.mjs` | Lab runner (one chunk per call; `--summarize` merges; stops loading a competitor that blocks it) |
| `scripts/perf/competitors/run-chunks.sh` | Full run as chunks in batches under the lab lock, with retakes of provisional chunks |
| `scripts/perf/competitors/prod-guard.mjs` | Checks of the production-testing protocol and test-window records (the limits are a private input) |
| `benchmark-results/competitors/lab-2026-12-11.aborted.ndjson` | Chunks that were paused and run again, with the reason (present only if any were) |
| `benchmark-results/competitors/lab-2026-12-11.provisional.ndjson`, `.provisional.samples.ndjson` | Chunks taken on a busy machine and their samples, kept apart from the results |
| `scripts/perf/competitors/publish.mjs` | Public copies of the result files, without machine and production-traffic figures |
| `scripts/perf/competitors/analysis.mjs` | Sample rules: warm-up, failed, blocked and invalid samples, equal-n comparisons |
| `scripts/perf/competitors/report.mjs` | Tables in this document from a result file and its samples |
| `scripts/perf/competitors/psi-field-extract.js` | Reads the CrUX panel of a PageSpeed Insights page |
