# Mission decision log

Newest first. Decision, evidence, main alternative.

- **2026-12-11: Keep removed details out of main's history.** This
  repository merges pull requests with merge commits, so every commit of a
  pull request joins main. When an earlier commit carries a detail that a
  later commit removed, the lane squashes the branch to a commit with an
  identical tree before merge, and the lead checks that the tree is
  unchanged. Alternative: ask for squash merges per pull request; rejected
  because stacked pull requests and the lab harness depend on commit ancestry.
- **2026-12-11: Security controls under faults stay out of public threads.**
  Public reviews of a security control (the lockdown gate, rate limits,
  administration checks) give the verdict and say the details went to the lane
  privately. How such a control behaves under faults, and its measured timing
  windows, stay in the maintainers' private records. The rules themselves stay
  in `docs/decisions.md`, and the code is public.
- **2026-12-11: Public records carry labels, not lab or production details.**
  Lab machine figures, host names, capacity and rate figures, defence state
  and local paths stay in private records; public records keep a label such
  as LAB or PROVISIONAL. A pre-push check on VELOCITY branches and a wrapper
  for pull request text refuse such details; a reviewer still compares example
  data with the private files, because a pattern check cannot see derived
  numbers. Alternative: review by eye only; rejected after details reached
  public pull requests.
- **2026-12-11: Every VELOCITY pull request waits for the maintainer's
  merge.** Since the human-only list was widened, all executing code, tests,
  scripts and these notes are human-only paths. Each pull request gets an
  independent review at a specific head; the maintainer merges from a list
  that names that head. Agents do not arm or enqueue them.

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
