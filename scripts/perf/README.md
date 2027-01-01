# VELOCITY verification harness

Independent checks for the VELOCITY performance mission
([`docs/performance/velocity/`](../../docs/performance/velocity/mission.md)).
Targets, routes and resource budgets are read only from
`acceptance-criteria.yaml` and `route-budgets.yaml`; nothing here restates a
budget value.

| File | Purpose |
| --- | --- |
| `bench.mjs` | Lab timing benchmark: Playwright/Chromium, throttled profiles, cold and warm cache, ABAB targets |
| `bench.config.json` | Profiles, observation window, blocked beacons, representative production URLs |
| `budgets.mjs` | Deterministic resource budgets per route, from a build served on a local stack |
| `budgets.config.json` | Compression definition, first-party domains, route instances for the local stack |
| `external-assets.json` | Pinned sizes of cross-origin CSS/JS (cdn2 vendor files are sha256-verified) |
| `fixtures/stack.mjs` | The real React host (`frontend/server.mjs`) in front of a fake API with synthetic events |
| `definitions_guard.py` | Fails a change that loosens targets or edits harness files without a decision-log entry |
| `checks/*.mjs` | Plug-in checks from other lanes (contract below) |
| `field_report.py` | Field percentiles from a `web_vitals_daily` export (mission state) |

Dependencies live in this folder's own `package.json` so its lockfile never
conflicts with the app's: `npm ci --prefix scripts/perf --ignore-scripts`.

## Timing benchmark

```sh
npm ci --prefix scripts/perf --ignore-scripts
npx --prefix scripts/perf playwright-core install chromium   # once per machine
node scripts/perf/bench.mjs --lock /tmp/moso-velocity-bench.lock --lane <lane> --routes fixture \
  --target base=local:../base-checkout --target candidate=local:.   # A/B of two builds
node --test 'scripts/perf/test/*.test.mjs'                  # unit tests
```

Options:
- `--routes production|fixture`: the route set in `bench.config.json`. Every
  route in `route-budgets.yaml` must have an instance.
- `--only`: route keys or paths. It marks the run as partial, and a value that
  matches nothing is an error.
- `--profiles`, `--cache` (`cold`, or `cold,warm`), `--runs` (default 15) and
  `--warmup-runs` (default 1).
- `--label` and `--out-dir` (default `moso-velocity/bench-results` in `$XDG_DATA_HOME`, or
  `~/.local/share`, outside any checkout). Results written inside a git work
  tree are a copy meant to be committed: they leave out the kernel release,
  the processor count and the load (`meta.os` keeps the OS type and
  architecture; labels and location stay). `--summarize` on a copy inside a
  work tree rewrites its `.ndjson` the same way.
- `--lock`, `--lane`, `--wait-for-quiet` and `--quiet-timeout-min`: see
  "Sharing a machine" below.

A `local:<checkout>` target serves that checkout's build on the fixture stack,
through a gzip proxy. Both the server render and the browser read the fixture
API. A fixture run sends nothing to the site's own hosts (see "Fixture runs
stay local" below). Google Fonts still loads, as in production.

A bad run count, an unknown cache state or a plan larger than `max_navigations`
is refused before anything is loaded.

Results:
- `<stamp>-<label>.json`: meta, summary and samples. The stamp has seconds, and
  a run never overwrites another.
- `.md`: the tables.
- `.ndjson`: samples as they finish. `--summarize file.json` rebuilds the
  summary from it.
- The exit code is 0 when every sample is valid, 2 when the run could not start
  and 3 when any sample failed or was invalid, or the run stopped early (a
  live-site stop or a lock overrun).

### Sharing a machine

Parallel browser harnesses slow each other down, and the mobile profile
multiplies that by its 4x CPU throttle. On 2026-12-11, lanes running in
parallel overloaded the lab workstation.

- `--lock FILE` (with `--lane NAME`): takes the lab lock for each chunk (every
  arm of one run, profile and route, usually under a minute) through the lab
  queue, and releases it between chunks.
  - The queue is a folder of tickets named `<time_ns>-<pid>-<lane>`
    (`VELOCITY_LAB_QUEUE`, default `/tmp/moso-velocity-queue`) whose processes
    are alive; whoever sees a dead ticket removes it.
  - Only the first ticket in queue order takes the lock. The order is: the
    running job, then the head (marked `state=head`, waiting for the lock),
    then short jobs (at most 15 minutes declared, or waiting an hour or more),
    then long jobs, oldest first within each. A ticket is marked
    `state=running` once it holds the lock.
  - Each chunk takes a new ticket and declares 15 minutes, a short job, so a
    job that queued during a chunk goes before the next one.
  - The lab's job wrapper (`velocity-lab-run`) and `lab-queue.mjs` use the same
    queue and the same order, so wrapped jobs and harness chunks share one order.
  - The lock is `lockf` on macOS and `flock` on Linux.
  - One hold is capped at 15 minutes, counted from the moment it holds the
    lock: past it, the overrun is logged next to the
    queue and the run stops as on SIGINT (results and ledger records are
    still written, exit code 3), which releases the lock.
  - A run that is already inside a queued job (the wrapper, or `lockf` on the
    same file) is refused, because it would wait for itself. Use either `--lock`
    or the wrapper, not both.
- Every sample records the host's 1-minute load as its navigation starts
  (`host_load1`) and the lock wait (`lock_wait_ms`, queue time included). The
  result records the processor count and whether the harness had uncommitted
  changes.
- `--wait-for-quiet N`: each chunk waits until the load is at most N. If the
  load stays higher for `--quiet-timeout-min` (default 30), the chunk is
  recorded as failed ("host busy") and nothing is loaded. CI runners do not use
  the gate.

### Dedicated runner

Since 2026-12-11 there is a dedicated timing runner in Finland, so lab
timings do not depend on what else runs on the lab workstation. Every result
file records the Chromium and Playwright versions, the host OS and the CPU
index, so a reader can tell the runner from the workstation and check that
both used the same browser. Set `PERF_LOCATION="Finland (lab runner)"` for
runs there.

Results from the runner and from the workstation are never mixed in one baseline or
comparison. How to reach the runner is in the maintainer's infrastructure map,
not in this repository.

### Running an A/B on the dedicated runner

`remote-lab.mjs` runs a fixture A/B on the dedicated runner from another
machine and brings the result files back:

```sh
VELOCITY_LAB_REMOTE='<command from the infrastructure map>' \
node scripts/perf/remote-lab.mjs --harness <ref> \
  --target base=main --target candidate=claude/my-change \
  --out-dir docs/performance/velocity/benchmark-results -- --routes fixture --runs 15
```

- `VELOCITY_LAB_REMOTE` (or `--remote`) is a shell command that starts `bash -s`
  as the runner's unprivileged user; the script arrives on its stdin.
- A ref is a branch, a tag or a full commit id of the public repository. The
  runner builds a commit only when one of the repository's own origin
  branches holds it, and pull request refs are refused: a fork's commits
  would otherwise run on the runner's network through `npm ci` and the build.
- `--harness <ref>` is the commit whose `bench.mjs` runs, so both arms are
  measured by the same harness. The runner refuses a harness that lacks the
  last change to the fixture safety nets, or one without `lab-queue.mjs`. The
  harness gets its own worktree; before the builds and again before timing,
  that worktree must be exactly its commit (nothing changed, nothing added
  except its `node_modules`), and its modules are installed afresh with
  install scripts off before each run.
- Each target commit is unpacked (`git archive`, no history) and built once
  by a separate build user. The runner's user runs commands as the build user
  only (a sudo rule for that user alone).
- While a target is timed, its host runs as the build user as well
  (`bench.mjs --target-user`). The harness stops the host by closing its
  supervisor's stdin (`fixtures/host-supervisor.mjs`). If the build user cannot
  start the runner's Node, the run stops. A harness without the option is
  refused.
- The runner must resolve no name of the live site. Before the builds and
  again right before timing, the runner script checks the site's names, a
  name made up for the run under the site's domain and the canary
  `example.com`: none may resolve, while `github.com` must. A direct query to
  a public resolver (`1.1.1.1`) must be refused. Otherwise the run is refused.
  The runner provides this itself (its own resolver answers nothing for the
  site or the canary, and only that resolver may send queries out); the
  canary lets anyone check the block without contacting the site. The
  harness's safety nets (mirror, resolver rules, Fetch net) still apply on
  top.
- The build directory holds builds only, each named by its commit; anything
  else in it is removed.
- Builds and harness copies unused for three days are removed, and the build
  cache stays under 5 GB with room for one more build as large as the largest
  it holds: past that, the least recently used builds go first, never one
  used in the last hour. No build starts while less than 20 % of the runner's
  disk is free or the cache has no room for it; builds run one at a time
  through the lab queue and check again when their turn comes. After each
  pruning the runner appends its cache size and free share to
  `~/lab/disk.log` and reports them on stderr.
- The options after `--` go to `bench.mjs`. `--target`, `--target-user`, `--lock`, `--lane`,
  `--out-dir` and the live-site options are set by `remote-lab.mjs` or refused:
  the runner never loads the live site.
- Builds and the harness install go through `lab-queue.mjs` and timing chunks
  through `bench.mjs --lock`, all on the runner's own lab queue, so neither
  runs during a timing chunk on the runner's cores. The fetches and the
  harness worktree are set up outside the queue (a few seconds of disk and
  network).
- Progress goes to stderr. The result files arrive as a tar stream on stdout.
  They are unpacked into a fresh directory first and moved into `--out-dir`
  only when every member is a regular file or a directory; anything else (a
  link, a device) refuses the whole archive and the exit code is 2.
  Otherwise the exit code is the runner's.
- Results unpacked into a checkout (such as `docs/performance/velocity/benchmark-results`)
  are rewritten without host detail before they land there, as `bench.mjs`
  writes any copy inside a git work tree; if that fails, nothing lands.
- Stopping `remote-lab.mjs` does not stop a run that has started on the runner;
  the run ends at its own caps.

`lab-queue.mjs <lane> <max-minutes> -- <command>` runs any command under the
same queue and lock, on macOS or Linux. `lab-queue.mjs --list` shows the queue.
Every job that goes through `lib/lock.mjs` (both of these) is logged as
queued, running and done, with the queue length and its wait. The default
queue's log is `~/.local/state/moso-velocity/queue-lengths.log`, as a reboot
empties `/tmp`; a private queue's log is `moso-velocity-queue-lengths.log`
next to it, and `VELOCITY_LAB_QUEUE_LOG` overrides both;
`lab-queue.mjs --stats [hours]` sums it up per hour, which is how a second
runner slot is judged.

### What a sample holds

- TTFB, with waiting time and redirects, and FCP.
- LCP with its element and the four subparts (TTFB, resource load delay,
  resource load duration, element render delay).
- CLS with the largest shift target and the sources of the top three shifts.
- TBT and long tasks.
- Transferred bytes by type, from DevTools network events, cross-origin
  included, and the request count.
- Third-party requests started before LCP, and render-blocking resources
  (`renderBlockingStatus`).
- The status, the final URL, the title, the arm's position in the chunk, the
  host load as the navigation starts and the lock wait.
- The throttle in force: `throttle_set` is the latency, bandwidth and CPU
  slowdown sent to the browser (both DevTools calls returned without error),
  and `throttle_readback` is what the page itself reports through
  `navigator.connection` (round-trip time rounded to 25 ms, downlink in
  Mbit/s, effective type). The CPU slowdown cannot be read back from the page.

LCP and CLS come from the web-vitals 6.2.2 attribution build, the version the
site's RUM uses, injected before page scripts. INP is not measured, because no
interaction is scripted; TBT is the lab proxy.

### Runs against the live site

A target on `mielenosoitukset.fi` or a subdomain follows the VELOCITY
production testing protocol, which the VELOCITY lead keeps outside this
repository. The harness refuses to start one without these options:
- `--prod`: says that the run is meant for the live site. It is refused on a
  run with no live target.
- `--prod-gate FILE`, or `VELOCITY_PROD_GATE`: the gate file, which the lead
  opens and closes. It gives the request budget per minute, the night window
  and the run ledger.
- `--owner-session ID`, or `VELOCITY_OWNER_SESSION`: the session that owns the
  run, for the ledger.
- `--planned-minutes N`: the run stops when this time is up.
- `--lock FILE`: the lab lock, taken through the lab queue.
- `--lane NAME`: the lane, named in the ledger and in the user agent marker
  `moso-velocity-lab/<lane>`, which every context and the `/health` probe
  send. The marker labels the traffic and gives it no trust.

A run cannot mix live targets with fixture stacks. Targets on any other host
than a loopback address, a fixture stack or the site are refused, because the
harness counts and limits requests only to the site's hosts.

During the run:
- **Ledger.** The harness writes a start record to the ledger before its first
  request to the site and an end record after its last. The start record
  holds the address the site sees, which never goes into a result file.
- **Budget.** Requests to the site's hosts are counted from the browser's own
  network events over a rolling minute. A request served from the cache or
  blocked in the browser is taken back.
- **Reservation.** Before each load, the harness waits until that page's
  requests fit the budget:
  - a page seen before reserves the most it needed before;
  - a page not seen yet reserves twice the most any page needed so far;
  - the very first load waits for an empty minute.
- **Cool-off.** After the lock is taken for the first chunk, or after another
  job was ahead in the queue, the harness holds the lock for `cool_off_ms` (60 s) before its first
  request. This lets another lane's requests leave the window.
- **Checks.** The gate file is read before every load. The address is checked
  before every chunk.
- **Build.** The site's `/health` is read once, inside the first chunk after
  the cool-off, with the marker, and counted like any other request.

The run stops at once on any of the following:
- a `cf-mitigated` response, or a 403, 429 or 5xx response, from any of the
  site's hosts, subresources included;
- an HTML TTFB over `stop_ttfb_ms` (3 s);
- the gate closing;
- the address changing or becoming unknown;
- the planned end;
- the night window.

A stop on a response marks the whole run invalid, because the protocol has
such a run re-run. The result file then says so, and the exit code is 3.

`--also-live-domains` can add a domain that is guarded the same way, for
example a local test server, so the guard can be tested without touching the
site. It cannot remove the site's own domains.

### Fixture runs stay local

Pages served by the React host refer to the site's subdomains: cdn2 for the
Bootstrap stylesheet, the web-vitals script, the default profile picture and
guide videos. The fixture stack's gzip proxy rewrites every absolute link to a
subdomain of the site in its text responses (HTML, CSS, JavaScript, JSON) to
`/__site-mirror/<subdomain>/<path>` (for example `/__site-mirror/cdn2/...`) on
a separate local origin of the stack, as cdn2 is a separate host, which
answers:
- `bootstrap.min.css` 5.3.0 comes from the `bootstrap` npm package.
- `web-vitals.iife.js` 6.2.2 comes from the `web-vitals` npm package.
- Both are checked against the sha256 that `scripts/upload_vendor_assets.py`
  pins for the copies on cdn2; a mismatch stops the stack from starting.
- Anything else answers 404, and the result lists it with a count.

The mirror sends cdn2's production headers: `Cache-Control: public,
max-age=2678400`, CORS open, no `Timing-Allow-Origin`. The page opens its
own connections to it and its files travel through the same emulated
network as the pages, but DevTools does not emulate DNS or TLS setup, so a
fixture run cannot measure a change to how cdn2 is preconnected; measure
that on the live site. Links to the bare origin (canonical links, `og:url`)
are left as they are.

A loopback or fixture target never shares a run with the live site; the
harness refuses such a mix before it starts. As a safety net, the browser in
every run that is not on the live site (fixture stacks and loopback targets)
cannot resolve the site's hosts, in the fully qualified form with a trailing
dot too (`--host-resolver-rules`, recorded in the result as `browser_args`;
a browser test proves each form against a catch-all sink), and any
request to them that is still made fails through the DevTools Fetch domain
(with or without a port, and in the fully qualified form with a trailing
dot) and is listed in the sample as `site_blocked`, with the browser's error
for each in `site_block_errors` (`net::ERR_BLOCKED_BY_CLIENT`, with or
without `.Inspector`, is the Fetch net; `net::ERR_NAME_NOT_RESOLVED` would be
the resolver rules). A load that sends a request to the site's hosts
(`site_requests` above 0) or has anything in `site_blocked` is invalid, its
target stops, the report says the run reached for the live site, and the
run exits 3.

The fixture host itself fails closed. The stack refuses to start it unless
every API URL it is given is a loopback URL, and it runs the host with
`fixtures/loopback-only.mjs` preloaded, which refuses any connection that is
not to a loopback address before its name is looked up. Before the host
starts, the guard tries two connections out (through `net` and through
`fetch`) to a TEST-NET address that leads nowhere; unless it refuses both,
the host does not start (exit 70). Without the guard, the host
would fall back to the production API when its API base is unset. A refused
connection is listed in the result (`refused_connections` on the target),
voids the load in which it happened, and makes the run exit 3.

`node scripts/perf/assert-no-site-contact.mjs <result .json files>` fails
unless each file is a run that was not on the live site, blocked the site's
hosts, completed loads, reached for the site in none of them, and had no
refused host connections. CI's A/A
calibration runs it on its results.

### Rules the harness enforces

**Validity.** A load is invalid when any of these holds:
- the final status is not 2xx;
- a `cf-mitigated` header is present (a Cloudflare challenge);
- the title is an interstitial ("Just a moment...", "Pieni hetki...");
- it ends on another host.

A redirect that ends on the same host with 200 is valid. An invalid sample is
kept out of every statistic and counted per arm, and its URL is not loaded again
in the run. A live (URL) target is stopped at its first 5xx or challenge; any
target is stopped after `max_consecutive_invalid` invalid loads in a row. The
harness never retries or solves a challenge.

**Order.** The arm order rotates with every run and route (ABBA for two arms),
and each sample records its position. Each cell's first run is a warm-up: it is
measured and kept out of the statistics.

**Pacing.** At most one navigation starts per second over all targets. A
live-site run also keeps to the gate's request budget (see above).

**Analytics.** No analytics request leaves the browser, so lab and
production runs never enter the site's statistics. The URLs in
`bench.config.json` `blocked_urls` (every `/api/analytics/*` endpoint:
pageview, event, vitals and track_view; the Cloudflare Web Analytics beacon)
are handled twice:
- An init script that runs before any page script answers the page's own
  `navigator.sendBeacon`, `fetch` (keepalive or not) and `XMLHttpRequest`
  calls to them as if sent (an XHR ends locally with 204 and its usual
  events), and counts them. Request blocking alone is not enough: on
  2026-12-11 a production run's `track_view` beacons reached the site
  although they were on the blocked list, and a beacon fired as a page goes
  away can leave after the DevTools session that blocks it.
- Requests that are still made are blocked with `Network.setBlockedURLs`,
  which keeps the HTTP cache on.

Each sample counts them: `analytics_stubbed` (answered in the page),
`analytics_blocked` and `analytics_sent`. A load with `analytics_sent` above
0 is invalid. Pages close before their context and the browser, while the
stub is still in place.

**Cache states.** Cold is a fresh browser context. Warm is the same URL loaded
again in that context.

**Statistics.**
- n, p50, p75, p95 and max (nearest-rank) per target, profile, cache state and
  URL, with failed and invalid counts.
- For two or more targets, the median difference (true median) with a seeded
  bootstrap 95% interval.
- The interval is given only when both arms have the same n, at least
  `min_n_for_ci` (15). Unequal n is reported, not compared, because an arm that
  lost its slow loads would look faster.
- The interval resamples each arm independently and is not corrected for the
  number of comparisons.

### Known limits

These are also written into every result file.
- Throttling is the DevTools protocol's request-level emulation, not
  packet-level.
- Chromium 145 reports response headers before the emulated delay, so lab TTFB
  excludes the emulated latency. The delay shows in FCP and LCP instead.
- CLS covers the load window only.
- The TBT window ends at the end of observation, not at TTI.
- Lab numbers never prove a field target.

`perf.yml` has a manual `workflow_dispatch` calibration: an A/A run of the same
build against itself on the CI runner (`calibration_runs`, default 15). Its
spread is the noise floor that any timing gate must clear. The job first runs
the browser test for runs that reach for the live site, and afterwards
`assert-no-site-contact.mjs` on its results, so a calibration that touched the
live site fails.

### Using the measurement from another runner

`scripts/perf/lib/measure.mjs` holds what `bench.mjs` uses for one page load:
- `newMeasuredContext(browser, profile, { blockedUrls, uaMarker, observer, siteBlock })`
  returns a fresh context with the profile's viewport, user agent, throttling
  and collector, as `{ context, page, cdp, tracker }`.
  - `uaMarker` is appended to the user agent.
  - `observer` receives the network events; pass a `createLiveGuard` guard
    from `lib/live-guard.mjs` for any load of the live site.
  - `siteBlock` (the site's domains) fails and records any request to the
    site's hosts; a fixture run passes it and launches the browser with
    `unresolvableHosts(domains)` from `lib/mirror.mjs`.
- `measure(page, tracker, url, { observation, pace, firstPartyDomains })`
  returns the sample fields, with `invalid` set when the load must not be
  counted.
- Also exported: `createPacer(ms)` (its `pace(origin, ms)` takes a per-origin
  gap), `networkTracker`, `metrics`, `party` and `invalidReason`.

Take profiles, observation and blocked URLs from `bench.config.json`, so a
runner with different journeys (such as the competitor runner) measures under
the same conditions.

## Budget check

```sh
npm run app:build                      # needs Python with Markdown on PATH
npm ci --prefix scripts/perf --ignore-scripts
node scripts/perf/budgets.mjs --out /tmp/budgets.json
node scripts/perf/budgets.mjs --app-root ../other-checkout --out /tmp/base.json
node scripts/perf/budgets.mjs --compare /tmp/base.json      # exit 1 on regressions
```

Exit codes: 0 ok, 1 regression (with `--compare`) or a budget failure (with
`--enforce`), 2 measurement error (for example a cross-origin asset with no
pinned size). An error never passes silently.

What it measures, per route instance in `budgets.config.json` (every route in
`route-budgets.yaml` must have one, or the run fails):

- **Initial JS / CSS, compressed.** Every script, module preload and stylesheet
  the served HTML names (scripting browser, so `<noscript>` is ignored), the
  static imports of each Vite chunk (from the client manifest) and the
  `@import` chain of each stylesheet, sized with gzip level 6. Production serves
  gzip at origin and edge; brotli 11 is recorded for reference. Async-loaded
  stylesheets (`preload` + `onload` swap) count: they are fetched for the
  initial view.
- **Initial total transfer**: HTML + initial CSS + initial JS. Fonts and images
  are not sized statically; `bench.mjs` measures the full transfer.
- **Render-blocking third-party JS**: third-party classic scripts in `<head>`
  without `async`, `defer` or `type=module`.
- **Third-party requests before essential content**: every third-party fetch the
  initial document and its first-party stylesheets start, except connection
  hints (`preconnect`, `dns-prefetch`). Hosts under `mielenosoitukset.fi`
  (including `cdn2.` and `api.`) are first-party.
- **Essential text in HTML**: the route's fixture text is present in the body
  of the served HTML with scripts, styles and `<noscript>` removed. Judged only
  for routes with `ssr: true`; for the others it is reported as information.
- Information only: redirects followed, HTML size, render-blocking resources.

Regressions (`--compare`): a value that was within budget and is now over, a
value already over budget that grew by more than the tolerance in
`budgets.config.json`, server-rendered text that disappeared, or a measurement
that errors or disappears. The candidate's harness measures both builds.

`node scripts/perf/budgets.mjs --refresh-external` refetches the pinned
cross-origin sizes (one request at a time, a second apart) after a vendor version changes.

## Plug-in checks (`checks/*.mjs`)

Other lanes add checks as files, not by editing `budgets.mjs`. A plug-in is an
ES module in `scripts/perf/checks/`:

```js
export const needsBrowser = false; // true: CI installs Chromium (playwright-core from scripts/perf)

/** Runs once against the local stack. Throwing records an error result. */
export default async function check(ctx) {
  // ctx.baseUrl      local React host as it is, e.g. http://127.0.0.1:41234 (byte checks only)
  // ctx.compressedUrl  the same pages gzipped, with links to the site's subdomains
  //                  rewritten to a separate local mirror: the URL a browser loads
  // ctx.browserArgs  Chromium switches that make the site's hosts unresolvable: pass them to launch()
  // ctx.apiUrl       fixture public API the host and the browser use, e.g. http://127.0.0.1:41233/api
  // ctx.pageOrigin   https://mielenosoitukset.fi (absolute URLs in the HTML)
  // ctx.instances    [{ path, label, route: { route, page_type, TTFB, LCP, INP, CLS, ssr } }]
  // ctx.resourceBudgets, ctx.acceptance   parsed definitions
  // ctx.manifest     Vite client manifest; ctx.appRoot, ctx.repoRoot
  // ctx.compression  { algorithm, level }; ctx.compressedSizes(buffer) -> { raw, gzip, br }
  return {
    check: 'bundle',            // defaults to the file name
    results: [{
      route: '/demonstrations', path: '/demonstrations', label: 'all',
      metric: 'route_chunk_kib', value: 12.3, unit: 'KiB',   // or 'count', 'ms', 'score', 'boolean'
      budget: 30,               // from the definitions, or null for information
      status: 'pass',           // 'pass' | 'fail' | 'info' | 'error'
      detail: {},               // optional, JSON
    }],
  };
}
```

A browser check loads `ctx.compressedUrl`, never `ctx.baseUrl`, and launches
Chromium with `ctx.browserArgs`, so it sends nothing to the live site (see
"Fixture runs stay local").

Plug-in results appear in the summary, count for `--enforce`, and take part in
`--compare` (by `check`, `path` and `metric`). A plug-in must not hard-code a
budget value that belongs in the definitions; propose it for
`acceptance-criteria.yaml` instead. Lab timings from a CI runner are noisy:
calibrate over at least 10 runs before turning one into a pass/fail check.

### Checks in this folder

- `checks/cls.mjs` (lane cls): cumulative layout shift of every route instance
  at 390x844 and 1440x900, the median of three loads, against the route's CLS
  budget (`cls_mobile`, `cls_desktop`). Listing routes also submit a search
  (`cls_filter_<profile>`). There is no throttling: fixture API answers arrive
  after 700 ms (900 ms while filtering) and images after 1.2 s, so late content
  always lands after the first paint, as on a slow phone. Google Fonts and every
  other third-party request are blocked, so font-swap shifts are not covered.
  Attribution and throttled traces against a real build:
  `docs/performance/velocity/cls-attribution.md`.

## Definitions guard

`python scripts/perf/definitions_guard.py --base <commit>` (CI uses `HEAD^1`;
its tests: `python -m unittest scripts/perf/test_definitions_guard.py`). It
compares `HEAD` with the base commit and never reads the working tree, so
commit a change before checking it.

- **Always fails:** a change that loosens a target. That means raising a
  target, removing a target, metric, route or file, lowering `min_samples`,
  changing a route's `ssr` flag to anything but `true`, or changing
  `routes_file` (route targets are compared in the file the base names). Only
  the maintainer approves it (the header of `acceptance-criteria.yaml`), by
  merging past the red check herself. Agents do not arm auto-merge on such a
  pull request.
- **Always fails, "refused":** a definition file in a form the guard (YAML
  1.1) and the harness (YAML 1.2) could read differently. A value either
  reads as a non-string must be a plain decimal, `true`, `false` or a null,
  with no anchors, aliases, tags, `<<` merge keys, directives or duplicate
  keys. `lib/definitions.mjs` refuses the same forms. So is a symlink or
  submodule at, under or above `scripts/perf/` or a definition file.
- **Fails unless `docs/performance/velocity/decision-log.md` gains a new dated
  entry** (`- **YYYY-MM-DD: ...**`): any other change to the definitions (the
  measurement block, a route's `page_type`, an added key or route; a new
  target number is stricter and passes), or any change to a protected
  harness file. That means every file under `scripts/perf/` except this
  README, whatever its name or type (scripts, plug-ins, tests, configs,
  dependency files, `.npmrc`), the protocol and the workflow. Added, edited,
  deleted and renamed files and mode changes all count; a renamed file
  counts under its old path too. Rewording or replacing an existing entry
  does not count.

CI runs the base commit's copy of the guard, so a change that edits the guard
is still judged by the guard it replaces. It runs first in its job, before any
code from the change, with the base, the parser version and the interpreter
chosen inside that one step; the guard's own tests run in a separate job.
The `status:` subtree is free to
change. The repository has no CODEOWNERS file by maintainer decision, so this
check is the protection.

## CI

`.github/workflows/perf.yml` runs the guard (`perf-definitions`), its tests
(`perf-guard-tests`) and the budget check (`perf-budgets`) on every pull
request and merge group, on GitHub-hosted runners. None is a required check
yet; the budget job's summary is in the run's step summary and its JSON in
the `perf-budgets` artifact.
