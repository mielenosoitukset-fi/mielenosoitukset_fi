# Mission decision log

Newest first. Decision, evidence, main alternative.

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
