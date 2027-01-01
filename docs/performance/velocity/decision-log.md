# Mission decision log

Newest first. Decision, evidence, main alternative.

- **2027-01-01: The lab scripts get a `--target-user` option.** While a target
  is timed, its host runs as the build user, and the build directory holds
  builds only, each named by its commit (`scripts/perf/README.md`). No target,
  budget or measurement definition changes. Evidence: the lab script tests; no
  timed run yet. Alternative: keep the runner's user for the host, rejected
  because a build and its host should run as the same user.
- **2026-12-20: Organization route ceiling raised from 105.2 to 105.7 KiB.**
  PR #1687 (image variants) was merged over the ceiling by maintainer
  exception, KRH decision KRH/2026/PAT/000001. The plain JSON import of the
  city catalog (no `?raw` + `JSON.parse`) saves about 0.1 KiB, which also
  brings `/mielenosoitukset-tanaan` back under 100 KiB; the rest is the
  exception. The ceiling only stops the known gap from growing; the 100 KiB
  target is unchanged. Alternative: keep 105.2 and leave the check red,
  rejected because it hides other pull requests' real regressions.
- **2026-12-11: Fix CSS loading and size reservation before server-rendering
  more routes.** The home page is client-rendered yet has the best CLS. Server-rendering it while core CSS still loads asynchronously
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
  `web_vitals_daily` histograms (upper bucket bounds).
