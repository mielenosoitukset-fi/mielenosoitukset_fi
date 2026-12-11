# Mission decision log

Newest first. Decision, evidence, main alternative.

- **2026-12-11: A second lab for fixture A/B runs on the dedicated runner.**
  The lab workstation was too busy with parallel lab jobs for steady
  timings, so `scripts/perf/remote-lab.mjs` runs a fixture A/B on the
  dedicated runner from another machine. The runner fetches the given refs
  from the public repository and refuses pull request refs and any commit
  that none of the repository's own origin branches holds (a fork's code
  would otherwise run on the runner's network). After an independent review
  it also refuses a harness older than the first one with the fixture safety
  nets, or one whose worktree differs from its commit, and gives the harness
  fresh modules before each run. A separate build user unpacks and builds
  each target commit once, so a target's install scripts cannot change the
  harness. No name of the live site resolves on the runner itself: the
  runner script checks that before the builds and again before timing,
  together with a canary name that is not the site and a direct query to a
  public resolver, and refuses the run otherwise. Builds and timing chunks
  share the runner's own lab queue (`lab-queue.mjs`, `bench.mjs --lock`, the
  same ticket rule as the Mac's `velocity-lab-run`, with `flock` on Linux),
  so the runner never builds while it times. Both labs order the queue as the
  Mac wrapper does since 2026-12-11: the running job, the head, short jobs
  (at most 15 minutes, or waiting an hour), then long jobs, with the time cap
  counted from the lock; a harness chunk declares 15 minutes. Results come
  back as files and are unpacked only when every member is a regular file or
  a directory; the runner holds no credentials. Alternative: a control
  channel that relays the Mac's lock, gate and ledger for live-site runs from
  the runner, not enabled here and ruled out while the runner blocks the
  site's names.
- **2026-12-11: Lab timing harness conditions.** `scripts/perf/bench.mjs`
  applies the protocol profiles with DevTools-protocol emulation in Chromium
  145 (Playwright 1.58.0) and injects the web-vitals 6.2.2 attribution build.
  Chromium delivers response headers before the emulated delay, so lab TTFB
  excludes emulated latency; TTFB claims use field data or the TTFB lane's
  server timings. Analytics and Cloudflare Web Analytics beacons never
  leave the browser, so lab runs never enter production statistics: after
  production `track_view` beacons got past the blocked URLs on 2026-12-11,
  the page's own `sendBeacon`, `fetch` and XHR calls to them are answered in
  the page and counted, the rest stay blocked, pages close before the browser,
  and a load whose analytics left the browser is invalid. After an independent
  review, a load is invalid when its final status is not 2xx, it carries
  `cf-mitigated`, its title is an interstitial, or it ends on another host:
  invalid samples are counted per arm and never enter statistics, and the run
  exits 3. Arm order rotates (ABBA for two arms), the first run per cell is a
  discarded warm-up, and a comparison interval needs equal n of at least 15
  per arm (an A/A simulation showed 34 % false intervals at n=2, 5.7 % at
  n=10). Every sample records the host's load and the lock wait,
  because on 2026-12-11 parallel lane harnesses overloaded the lab
  workstation. Results
  go outside the repository by default, and a copy written inside a git
  work tree, which could be committed, leaves out the load, the kernel
  release and the processor count. Timing
  runs there take `/tmp/moso-velocity-bench.lock` per chunk through the lab's
  ticket queue, the one the lab's job wrapper uses, because the bare lock is
  not fair. The queue goes in the wrapper's order: the running job, the head,
  short jobs (at most 15 minutes, or waiting an hour), then long jobs; a
  chunk declares 15 minutes and its time cap counts from the lock. Fixture runs
  rewrite links to the site's subdomains to a local mirror that answers
  cdn2's vendor files from hash-checked npm copies, and make the site's hosts
  unresolvable in the browser, so lab and CI runs send nothing to the site.
  A run against the live site is refused unless it follows the VELOCITY
  production testing protocol: `--prod`, a gate file, a run ledger, a counted
  request budget over a rolling minute with waits before each load, a user
  agent marker, and a stop at the first challenged, 403, 429 or 5xx response
  from any of the site's hosts, slow HTML TTFB, gate change, address change,
  planned end or night window. Other remote hosts are refused, because the
  harness counts requests only to the site's hosts. Alternative: Lighthouse, rejected because it cannot interleave two
  targets or report the LCP subparts and CLS sources per run in one file.
- **2026-12-11: Local runs never reach the live site.** After another lab
  sent unmarked requests to production, the lead accepted the fixture safety
  net on conditions, which the harness now enforces. In every run that is not
  on the live site, a load that sends or tries to send a request to the
  site's hosts is invalid and the run exits 3; a loopback or fixture target
  never shares a run with the live site. The fixture stack's React host gets
  loopback API URLs only and runs under `fixtures/loopback-only.mjs`, which
  refuses any connection that is not to a loopback address, voids the load
  and exits the run 3, and which checks itself before the host starts (exit
  70 if it cannot catch a test connection). CI's A/A calibration fails unless
  its results show no contact with the site (`assert-no-site-contact.mjs`).
  Alternative: dropping the safety net so blocked requests could not hide a
  leak, rejected because a void run shows the leak as plainly and the net
  still keeps the request from going out.
- **2026-12-11: Every file under `scripts/perf/` but its README is
  protected, and symlinks there are refused.** The review added files the
  guard's name patterns missed (`.npmrc`, `lib/*.cjs`, `*.ts`, `*.sh`) and a
  `checks` symlink to a plug-in elsewhere, which `budgets.mjs` imported and
  ran, all with no decision entry. The guard now protects the whole folder
  and always fails a symlink or submodule at, under or above it or a
  definition file. Alternative: extend the patterns, rejected because the
  next file type would slip through the same way.
- **2026-12-11: Route targets stay in the file the base names.** The review
  pointed `routes_file` at a new file with the home page's TTFB and LCP at
  9000 ms, added a decision entry, and the guard passed, because it compared
  only `route-budgets.yaml`. A change to `routes_file` now counts as loosened,
  and the guard compares route targets in the file the base names.
  Alternative: follow the new file, rejected because a new file has no base
  to compare with.
- **2026-12-11: Definition files use only YAML both parsers read alike.** The
  guard reads YAML 1.1 (PyYAML) and the harness YAML 1.2, and the review
  found targets they read differently with no decision entry: `0144` (100 or
  144), `1_00` and `5:00` (a number or a string, which turns the harness's
  checks off), `.nan` (no comparison fails), and a `<<` merge key (a budget
  or no budget). Both now refuse such forms: a plain scalar either version
  reads as a non-string must be a plain decimal, `true`, `false` or a null,
  and anchors, aliases, tags, directives and duplicate keys are refused; the
  harness also requires every target to be a finite number. Alternative:
  load YAML 1.2 in the guard, rejected because the guard would then depend
  on a second parser to agree with the first.
- **2026-12-11: The definitions guard judges commits, before any code from
  the change runs.** An independent review showed that the change's own
  guard tests ran before the base's guard in the same CI job, so they could
  point the guard at another base or put the base's files back on disk and
  turn it green. The guard now compares `HEAD` with the base commit and never
  reads the working tree; its CI step runs first, chooses the base, the
  interpreter and a pinned PyYAML itself, and the change's tests run in a
  separate job. Alternative: keep one job and trust its earlier steps,
  rejected because any of them could be code from the change.
- **2026-12-11: Machine-enforced protection of definitions instead of
  CODEOWNERS.** The repository has no CODEOWNERS file by maintainer decision,
  and agents follow process rules only about half the time, so
  `scripts/perf/definitions_guard.py` (CI job `perf-definitions`) always
  fails a change that loosens a target or drops a route (only the maintainer
  merges past it), and fails any other change to the definitions or to a
  harness file (renames included) unless this log gains a new dated entry.
  CI runs the base commit's copy of the guard, so a change cannot weaken the
  guard and loosen a target at once. The `status:` subtree stays free. Resource budgets are checked
  deterministically by `scripts/perf/budgets.mjs` (CI job `perf-budgets`)
  from the build served on a local stack with fixture data; compression is
  gzip level 6 because production serves gzip (app-*.js 127608 B on the wire,
  127489 B locally). Both jobs report only until the lead proposes them as
  required checks; timing gates wait for noise calibration over at least 10
  CI runs. Alternative: a reviewer-only rule, rejected because it is not
  enforced.
- **2026-12-11: Fix CSS loading and size reservation before server-rendering
  more routes.** The home page is client-rendered yet has the best CLS (p95
  0.03-0.06). Server-rendering it while core CSS still loads asynchronously
  would paint unstyled content first and likely raise CLS. Alternative:
  SSR first, rejected for that reason.
- **2026-12-11: One writer for the document head.** `headMarkup` in
  `frontend/src/app/render.tsx` is where CSS, fonts, icons and SSR meet. The
  critical-path lane owns it; other lanes stack on its PRs instead of editing
  it in parallel.
- **2026-12-11: No HTML edge-cache change without approval.** Prepare evidence
  and tests; see blockers.md.
- **2026-12-11: Sample minimums for percentile claims** (p50/p75 100, p95 400,
  p99 2000 per segment and window). A p99 from fewer samples is reported as
  insufficient, not as a result.
- **2026-12-11: Field data source.** Percentiles come from the existing
  `web_vitals_daily` histograms (upper bucket bounds). The 28-day site-wide
  result reproduces the admin dashboard (TTFB mean 339 ms vs 345 ms shown for
  a window one day different), so the export and the calculation agree.
