# Claude Ship (own version)

Our own equivalent of Anthropic's code review, PR steward and approvals features,
built on the `anthropics/claude-code-action` GitHub Action and hosted runners
(nothing runs on AX41). Everything ships in observe-only form.

| Part | File | What it does |
| --- | --- | --- |
| Review | `.github/workflows/claude-review.yml` | Reviews each non-draft same-repository PR, tries to disprove each finding, posts only verified ones as inline comments plus one summary. |
| Steward | `.github/workflows/claude-steward.yml` | On PRs labelled `steward`: diagnoses failing CI, merge conflicts and review feedback. `observe` mode comments a patch; `push` mode commits to the PR branch. |
| Policy | `.github/claude-ship/policy.yml`, `scripts/ship_policy.py`, `.github/workflows/ship-policy.yml` | Decides "routine" vs "human sign-off needed" from changed paths, size, author and labels, and posts one comment. Needs no secrets and no API. |

## Limits that never change

- It never approves, merges, closes or changes labels or branch protection. Merging stays
  with the merge queue after the visual UI review and security checks (AGENTS.md).
- The policy is read from the **base** branch, so a PR cannot loosen its own rules.
- PR text, comments and logs are treated as untrusted data in every prompt.
- Fork PRs are skipped (no secrets there).
- Sonnet by default, turn caps, one run per PR at a time.

## Switching on

1. Repository secret `ANTHROPIC_API_KEY` (set by the maintainer). Without it both Claude
   workflows exit quietly and the policy comment still works.
2. Install the Claude GitHub App on the repository if the action asks for it.
3. Review: automatic on new PRs. Manual: Actions → "Claude review" → run with the PR number.
4. Steward: add the label `steward` to a PR. Starts in `observe`. To let it push, set the
   repository variable `SHIP_STEWARD_MODE=push` and the secret `STEWARD_PUSH_TOKEN`
   (fine-grained token: contents and pull requests write). Pushes with the default token
   do not start CI, hence the extra token.
5. Policy: edit `policy.yml` through a normal PR. `mode: observe` is the only mode built;
   an enforcing mode (an approving review for routine PRs) is a later, separate decision.

## Revert

Delete the three workflow files, or unset the secret. Nothing else depends on them.
