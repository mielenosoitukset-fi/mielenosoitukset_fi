# VELOCITY: public site performance mission

Goal: make the public site fast for real visitors on real phones and networks,
including major-event traffic spikes, without trading away security, privacy,
accessibility, correctness or timely event information. The targets in
[acceptance-criteria.yaml](acceptance-criteria.yaml) and
[route-budgets.yaml](route-budgets.yaml) apply now; there are no easier
intermediate milestones.

## Resuming in a fresh session

1. Read this file, `acceptance-criteria.yaml` and `route-budgets.yaml`.
2. Read `progress.md` (workstreams, owners, open PRs) and `blockers.md`.
3. Check `git log origin/main -- docs/performance/velocity` and open PRs.
4. Pick the highest-value unresolved objective and continue it.

## Rules every workstream follows

- Experiment protocol: problem, baseline commit, reproducible experiment,
  suspected mechanism, expected effect, smallest change, tests, comparison
  under identical conditions, side effects, keep only with evidence. Record
  each material experiment as one file in `experiments/` (see its README).
- Repeated, interleaved baseline/candidate trials. Report n, spread and
  percentiles; do not claim from one run.
- Lab results never prove field targets. Field targets for deployed changes are
  `IMPLEMENTED_AWAITING_FIELD_VALIDATION` until post-deploy RUM reaches the
  sample minimums.
- No target, route or measurement definition changes to pass one's own PR.
- No production infrastructure change (Cloudflare rules, Apache, systemd,
  database indexes) without the maintainer's approval; prepare it with
  evidence, rollback and tests instead.
- Rendered UI changes need the independent visual SHIP (`AGENTS.md`).
- Never put secrets, personal data or new internal topology (private
  addresses, host names, credentials, paths beyond what public docs already
  state) in artifacts. The coarse request path below is already public in
  `docs/react-ssr-app.md` and `docs/production-deployment.md`.
- "Impossible" needs a report in `impossibility-reports/` per the protocol.

## Files

| File | Purpose |
| --- | --- |
| `acceptance-criteria.yaml` | Targets, sample minimums, current status |
| `route-budgets.yaml` | Per-route p95 budgets |
| `baseline.json` | Field percentiles 2026-11-14..2026-12-11 by device and route |
| `architecture-findings.md` | Verified facts about the request path and page loading |
| `benchmark-protocol.md` | Lab test conditions and how to run the harness |
| `experiments/` | One JSON record per material experiment |
| `benchmark-results/` | Machine-readable lab results |
| `progress.md` | Workstreams, owners, state, next actions |
| `blockers.md` | Evidenced blockers only |
| `decision-log.md` | Mission decisions and alternatives |
| `impossibility-reports/` | Constraint reports |
| `final-verification.md` | Acceptance matrix at hand-off |

`scripts/perf/field_report.py` turns an export of `web_vitals_daily`
documents into percentiles by any of `device`, `page_type`.

`baseline.json` is reproducible byte for byte:
`python3 scripts/perf/field_report.py --baseline <export.json> 2026-12-11T11:10Z`.
Its `export_sha256` identifies the export. The export holds daily per-route
sample counts, so it stays outside the public repository, read-only, with the
lead (`web_vitals_export_2026-12-11T1110Z.json`).
