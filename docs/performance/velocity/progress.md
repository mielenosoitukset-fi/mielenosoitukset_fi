# Progress

Lead: the VELOCITY coordinator session (a Claude Code session).

## Workstreams

State at the end of 11 December 2026. Every VELOCITY pull request touches
human-only paths, so each one waits for the maintainer's merge after an
independent review; agents do not merge or arm them.

| Lane | Scope (files owned) | Merged | Open (state) |
| --- | --- | --- | --- |
| Mission state | `docs/performance/velocity/`, `scripts/perf/field_report.py` | #1622, #1626 | this update |
| Critical path | `headMarkup` in `render.tsx` (sole writer), public CSS, fonts, icons | #1636, #1657, #1667 | #1643 to #1647 stack (reviewed), #1683 (reviewed), #1678 (draft) |
| SSR / early content | route branches in `render.tsx`, loaders, screens | #1630 | #1655, #1656, #1654, #1679 (reviewed) |
| CLS | React components and pages; layout-stability check | | #1664 (reviewed), #1665 (reviewed, stacked on #1628) |
| Bundle / INP | Vite configs, `client.tsx`, lazy boundaries, bundle budget | #1629 | #1634, #1637, #1685, #1691 (reviewed), #1661 |
| RUM integrity | `site_analytics.js`, `utils/site_analytics.py`, vitals endpoint, admin view | #1631, #1640, #1650 | #1652, #1651, #1690, #1680, #1658 (reviewed) |
| TTFB / delivery | Server-Timing, origin tail, cookie path, edge-cache preparation | #1623, #1624, #1627, #1638 | #1633 and #1653 (edge cache, reviewed), #1649, #1673, #1675, #1666, #1689 (reviewed) |
| Verification | `scripts/perf/` harness, budgets, CI job | | #1628, #1632, #1669 (reviewed) |
| Load / resilience | `scripts/perf/load/`, degradation fixes | | #1681, #1684 (lockdown gate, reviewed), #1688 (load kit, reviewed) |
| Competitor benchmark | `competitor-benchmark.md`, `benchmark-results/competitors/` | | #1686 (draft, run in progress) |
| LCP tail | listing mobile LCP tail; `lcp-tail.md` | | #1639 (reviewed), #1687 (picture copies, reviewed; code scanning runs after #1639 merges) |
| Adversarial review | an independent reviewer per pull request, before the maintainer merges | lead | ongoing |

"Reviewed" means an independent review returned SHIP at a specific head. The
maintainer's merge list names that head; a newer head needs a fresh check.

## Done

- 2026-12-11: field baseline exported and reproduced; architecture findings
  recorded; mission state initialized.
- 2026-12-11: 14 VELOCITY pull requests merged (see the table). About 40 more
  are open, most of them reviewed and waiting for the maintainer's merge.
- 2026-12-11: public records now carry labels instead of lab, host or
  production details; a pre-push check and a checked wrapper for pull request
  text enforce this on VELOCITY branches.

## Next

- The maintainer merges the reviewed pull requests; the lead delta-checks any
  head that changes first.
- After the merges: the lab reruns the field-facing comparisons on the merged
  main and the field data shows whether the targets moved. Lab results and
  telemetry alone are not counted as gains.
- SSR for `/` waits for the critical-path CSS change (decision-log.md).
- The competitor run finishes, then #1686 is reviewed.
