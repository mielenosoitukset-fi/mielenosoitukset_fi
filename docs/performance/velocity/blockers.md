# Blockers

Only evidenced blockers. Each: objective, what blocks it, evidence, who or
what can unblock it, what continues meanwhile.

- **HTML edge caching (TTFB) needs maintainer approval.** Caching anonymous
  public HTML at Cloudflare changes production infrastructure and content
  staleness. AGENTS.md requires explicit approval for infrastructure changes.
  Meanwhile the TTFB lane prepares the design, staleness/cancellation tests and
  rollback, and works on origin-side latency.
