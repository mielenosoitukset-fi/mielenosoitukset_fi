# Progress

Lead: the VELOCITY coordinator session (Claude Code on the maintainer's Mac).

## Workstreams

| Lane | Scope (files owned) | Owner | State | PR |
| --- | --- | --- | --- | --- |
| Mission state | `docs/performance/velocity/`, `scripts/perf/field_report.py` | lead | reviewed SHIP, merging | #1622 |
| Critical path | `headMarkup` in `render.tsx` (sole writer), public CSS, fonts, icons | `velocity-critpath` (Opus) | started 2026-12-11 | |
| SSR / early content | route branches in `render.tsx`, loaders, screens (detail, today, calendar, home, submit) | `velocity-ssr` (Opus) | started 2026-12-11 | |
| CLS | React components/pages; layout-stability test | `velocity-cls` (Sonnet) | started 2026-12-11 | |
| Bundle / INP | Vite configs, `client.tsx`, lazy boundaries, bundle budget | `velocity-bundle` (Sonnet) | started 2026-12-11 | |
| RUM integrity | `site_analytics.js`, `utils/site_analytics.py`, vitals endpoint, admin view | `velocity-rum` (Sonnet) | started 2026-12-11 | |
| TTFB / delivery | Server-Timing, origin tail, slug redirect, cookie path, edge-cache prep | `velocity-ttfb` (Sonnet, Opus consult) | started 2026-12-11 | |
| Verification | `scripts/perf/` harness, budgets, CI job | `velocity-bench` (Sonnet) | started 2026-12-11 | |
| Load / resilience | `scripts/perf/load/`, capacity envelope, degradation fixes | `velocity-load` (Sonnet) | started 2026-12-11 (split from TTFB) | |
| Competitor benchmark | `competitor-benchmark.md`, `benchmark-results/competitors/` | `velocity-competitors` (Sonnet) | started 2026-12-11 (split from verification) | |
| LCP tail | why listing mobile LCP p99 is 15-30 s; `lcp-tail.md` | `velocity-lcp-tail` (Sonnet) | started 2026-12-11 | |
| Adversarial review | per-PR review by a separate reviewer agent before merge of major claims | lead | ongoing | |

## Done

- 2026-12-11: field baseline exported and reproduced; architecture findings
  recorded; mission state initialized.

## Next

- Lanes report in their PRs; the lead updates this table and runs adversarial review on major claims.
- SSR for `/` waits for the critical-path CSS change (decision-log.md).
