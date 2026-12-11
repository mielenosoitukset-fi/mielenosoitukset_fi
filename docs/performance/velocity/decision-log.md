# Mission decision log

Newest first. Decision, evidence, main alternative.

- **2026-12-11: Layout stability is checked with fixed delays, not
  throttling.** `scripts/perf/checks/cls.mjs` loads every route instance of
  the fixture stack at 390x844 and 1440x900 and compares the median CLS of
  three loads with the route's CLS budget. Late content arrives after fixed
  delays (fixture API 700 ms, 900 ms while filtering; images 1.2 s), so the
  first paint always comes first and the result does not depend on the
  runner's speed. That makes it a layout check rather than a timing check, so
  it does not wait for the 10-run timing calibration. Web fonts are blocked,
  so font-swap shifts are left to throttled traces
  (`docs/performance/velocity/cls-attribution.md`). Alternative: CPU and
  network throttling like the field, rejected because the result would then
  depend on the runner.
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
