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
6. It serves an automated browser that identifies itself (the mission
   harness's user agent ends in `moso-velocity-bench/1`). Bot protection is
   never bypassed, and CAPTCHAs and challenges are never solved.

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

Field data describes real Chrome users over 28 days. Each site's users differ
(devices, networks, which pages they open), so these numbers say how each
service performs for its own visitors, not how the sites would compare under
identical conditions. That is what the lab section is for.

**Source and method.** The keyless PageSpeed Insights API was the planned
source, but at 13:31 it answered HTTP 429 "Quota exceeded for quota metric
'Queries per day'" (the shared anonymous quota). The CrUX API and CrUX History
API need an API key, and none was created, so **no CrUX History series was
collected**. Instead the public PageSpeed Insights page (pagespeed.web.dev) was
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

**Reading the field data.**

- On phones, mielenosoitukset.fi has the lowest origin INP of the five (80 ms)
  and the second-lowest LCP (1.3 s, after vasemmisto.fi at 0.8 s). It is not
  the fastest origin in this sample on LCP, FCP or TTFB.
- On desktop, mielenosoitukset.fi fails Core Web Vitals on CLS (0.18), as do
  the Helsinki and Turku calendars; vasemmisto.fi and ticketmaster.fi pass.
- The origins are not like for like. vasemmisto.fi is a whole organisation
  website (mostly articles), ticketmaster.fi includes the ticket shop, and the
  city calendars and mielenosoitukset.fi are event services only.
- While the site's shield has Cloudflare's Under Attack mode on, first-time
  visitors to `mielenosoitukset.fi/` get a challenge page before the home page
  (see 3.1). It was on from 13:17:24 on 2026-12-11, and the lead estimates such
  windows add up to about 5 hours per 28 days. CrUX may count the challenge page
  as the navigation, and the site's own RUM only sees the page after it, so
  neither shows the full wait for the home page in those windows.

## 3. Lab benchmark

### 3.1 Conditions

Every site was measured with the same browser, machine, network emulation and
order, in one session.

- **Machine and place:** the maintainer's Mac in Helsinki on its usual
  connection. The network path from Helsinki to each site's servers is part of
  the result.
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
- **User agent:** the harness's, which ends in `moso-velocity-bench/1`, so each
  site can see a benchmark is visiting. `navigator.webdriver` stays true.
- **Cache:** *cold* is the first navigation in a fresh browser context; *warm*
  is a second navigation to the same URL in the same context right after.
- **Consent:** nothing is clicked before the cold measurement. After it, if the
  page shows a button whose whole text is a "decline non-essential" choice
  ("Hylkää kaikki", "Kiellä", "Vain välttämättömät evästeet", "Hyväksy vain
  välttämättömät evästeet" and similar), it is clicked, so the warm visit is a
  returning visitor who declined. Nothing is ever accepted.
- **Observation window:** until the load event, then network idle (500 ms
  without requests, at most 15 s), then 3 s more; at most 45 s per load.
- **Beacons:** requests matching `*/api/analytics/*`,
  `*static.cloudflareinsights.com/*` and `*/cdn-cgi/rum*` are blocked on every
  site, as in the harness, so lab runs do not enter the site's own statistics.
- **Runs and order:** <!--RUNS--> runs for every site, step, profile and cache
  state. Within each run, for each profile and step, the sites are visited in
  turn, starting from a different site each run, so drift over the hours of the
  run spreads evenly across sites.
- **Politeness:** ordinary page loads only, never more than one navigation per
  host every 2 s (in practice minutes apart, because the other sites are
  visited in between), no forms, no accounts, no search typing: search and
  filter pages are opened by URL.

**Not measurable.** Three steps could not be measured, and none is counted as
slow:

- `mielenosoitukset.fi/` (home): from 13:17:24 on 2026-12-11 the site's shield
  had Cloudflare's Under Attack mode on, and the rule that lets European
  visitors skip it excludes `/`, `/robots.txt` and `/sitemap.xml`. So `/`
  answered every automated browser and plain HTTP client with a challenge
  (HTTP 403, `cf-mitigated: challenge`, "Pieni hetki..."), while every other
  route answered normally. A lab load would measure the challenge page, and
  completing the challenge would be bypassing bot protection, so the home step
  is left out for this site. The result file records whether `/` was still
  challenged at the start and end of the run.
- `ticketmaster.fi` event pages (detail): HTTP 403 with an empty page.
- tapahtumat.hel.fi and vasemmisto.fi search: no URL-addressable event search.

### 3.2 Journeys

The steps follow what a visitor does: open the front page, find the list of
upcoming events, open one event, filter the list by place, and search. "Essential
information on mobile" is the detail page on the mobile profile, measured as the
time until the event's heading text is visible.

| Step | mielenosoitukset.fi | tapahtumat.hel.fi | kalenteri.turku.fi | vasemmisto.fi | ticketmaster.fi |
| --- | --- | --- | --- | --- | --- |
| home | not measurable | `/fi` | `/fi-FI` | `/` | `/` |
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

<!--LIMITS-->

## 5. Reproducing

The runner and its inputs are in `scripts/perf/competitors/`:

```bash
cd scripts/perf/competitors && npm ci
```

```bash
node scripts/perf/competitors/journeys.mjs --verify
```

```bash
node scripts/perf/competitors/journeys.mjs
```

```bash
node scripts/perf/competitors/report.mjs docs/performance/velocity/benchmark-results/competitors/<result>.json docs/performance/velocity/benchmark-results/competitors/field-crux-2026-12-11.json
```

`--verify` loads every journey URL once without throttling and prints status,
title and whether the event heading was found; run it first, because event
pages expire. The full run takes about six hours. `--sites`, `--steps`,
`--profiles` and `--runs` narrow it.

`journeys.mjs` takes its conditions, collector and statistics from the mission
harness (`scripts/perf/bench.config.json`, `lib/collector.mjs`,
`lib/stats.mjs`) when they are on the branch, and otherwise from the copies
next to it (`conditions.json`, `collector-mirror.mjs`, `stats-mirror.mjs`).
Each result file names the files that ran and their SHA-256, so a reader can
tell which was used.

Files:

| File | Content |
| --- | --- |
| `benchmark-results/competitors/field-crux-2026-12-11.json` | CrUX values for all 19 candidate URLs, raw strings and parsed numbers |
| `benchmark-results/competitors/<!--LAB_FILE-->.json` | Lab run metadata and summary (percentiles, comparisons, outcome counts) |
| `benchmark-results/competitors/<!--LAB_FILE-->.ndjson` | Every lab sample, one per line |
| `scripts/perf/competitors/sites.json` | Included sites, journey URLs, reasons for steps that are not measurable |
| `scripts/perf/competitors/journeys.mjs` | Lab runner |
| `scripts/perf/competitors/report.mjs` | Tables in this document from a result file |
| `scripts/perf/competitors/psi-field-extract.js` | Reads the CrUX panel of a PageSpeed Insights page |
