# Blockers

Only evidenced blockers. Each: objective, what blocks it, evidence, who or
what can unblock it, what continues meanwhile.

- **Field verification waits for the merges.** The targets are field
  measurements, so no gain counts until the changes are merged, deployed and
  visible in the field data. Every VELOCITY pull request touches human-only
  paths and waits for the maintainer's merge. Meanwhile the lanes keep their
  pull requests reviewed and current, and the lead delta-checks any head that
  changes.
- **HTML edge caching: approved, waiting for merge.** The maintainer approved
  it on 11 December. #1633 prepares it switched off; #1653 activates it after
  #1633 is live.
- **Lockdown gate trade-offs need the maintainer's acceptance.** #1681 and
  #1684 follow the lockdown rule of 18.11.2026; two Flask trade-offs are
  described in `docs/decisions.md` and put to the maintainer. Merging the two
  pull requests accepts them.
- **Production changes prepared, not applied.** An origin overload-isolation
  change (one web server setting) and the picture-copy backfill (#1687) change
  production and need the maintainer's explicit approval. Both are prepared
  with tests and rollback; neither runs before that approval.
