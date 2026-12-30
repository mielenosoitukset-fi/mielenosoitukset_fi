# VELOCITY performance work

This folder holds the parts of the VELOCITY performance work that the code uses:

- `acceptance-criteria.yaml`: the field targets and minimum sample counts.
- `route-budgets.yaml`: per-route bundle budgets that `scripts/perf/bundle_budget.mjs` checks.
- `benchmark-protocol.md`: how lab benchmarks are run and what they can and cannot prove.
- `server-timing.md` and `rum-integrity.md`: how the timing headers and field measurement work.
- `decision-log.md`: decisions about targets and measurement definitions. `scripts/perf/definitions_guard.py`
  requires a new entry here when a change touches those definitions.

Mission notes, research, lab results and experiment records are kept outside this public
repository. Code and configuration changes that come out of that work land here as normal
pull requests.
