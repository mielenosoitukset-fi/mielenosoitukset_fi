# Benchmark protocol

Owned by the verification lane. Until the harness lands, any lab claim states
its own conditions in full.

Required for every lab comparison:

- Fixed commit for baseline and candidate; same machine, browser and version.
- Profiles: mobile (Moto G Power class: 4x CPU slowdown, 150 ms RTT,
  1.6 Mbit/s down, 750 kbit/s up, 390x844 viewport) and desktop (no CPU
  slowdown, 40 ms RTT, 10 Mbit/s, 1440x900).
- Cold cache (fresh browser context) and warm cache (second visit) separately.
- At least 15 runs per route, profile and cache state; baseline and candidate
  interleaved (ABAB) to cancel drift.
- Report p50, p75, p95, max, n; for comparisons the median difference with a
  bootstrap 95% confidence interval.
- Routes: every route in `route-budgets.yaml`, with representative ids
  (with/without image, recurring, cancelled, long text).
- Production runs: ordinary page loads only, rate-limited (at most one
  navigation per second), never load testing. Load tests run on preview or a
  local stack only.
