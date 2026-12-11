# VELOCITY verification harness

Independent checks for the VELOCITY performance mission
([`docs/performance/velocity/`](../../docs/performance/velocity/mission.md)).
Targets, routes and resource budgets are read only from
`acceptance-criteria.yaml` and `route-budgets.yaml`; nothing here restates a
budget value.

| File | Purpose |
| --- | --- |
| `budgets.mjs` | Deterministic resource budgets per route, from a build served on a local stack |
| `budgets.config.json` | Compression definition, first-party domains, route instances for the local stack |
| `external-assets.json` | Pinned sizes of cross-origin CSS/JS (cdn2 vendor files are sha256-verified) |
| `fixtures/stack.mjs` | The real React host (`frontend/server.mjs`) in front of a fake API with synthetic events |
| `definitions_guard.py` | Fails a change that loosens targets or edits harness files without a decision-log entry |
| `checks/*.mjs` | Plug-in checks from other lanes (contract below) |
| `field_report.py` | Field percentiles from a `web_vitals_daily` export (mission state) |

Dependencies live in this folder's own `package.json` so its lockfile never
conflicts with the app's: `npm ci --prefix scripts/perf --ignore-scripts`.

## Budget check

```sh
npm run app:build                      # needs Python with Markdown on PATH
npm ci --prefix scripts/perf --ignore-scripts
node scripts/perf/budgets.mjs --out /tmp/budgets.json
node scripts/perf/budgets.mjs --app-root ../other-checkout --out /tmp/base.json
node scripts/perf/budgets.mjs --compare /tmp/base.json      # exit 1 on regressions
```

Exit codes: 0 ok, 1 regression (with `--compare`) or a budget failure (with
`--enforce`), 2 measurement error (for example a cross-origin asset with no
pinned size). An error never passes silently.

What it measures, per route instance in `budgets.config.json` (every route in
`route-budgets.yaml` must have one, or the run fails):

- **Initial JS / CSS, compressed.** Every script, module preload and stylesheet
  the served HTML names (scripting browser, so `<noscript>` is ignored), the
  static imports of each Vite chunk (from the client manifest) and the
  `@import` chain of each stylesheet, sized with gzip level 6. Production serves
  gzip at origin and edge; brotli 11 is recorded for reference. Async-loaded
  stylesheets (`preload` + `onload` swap) count: they are fetched for the
  initial view.
- **Initial total transfer**: HTML + initial CSS + initial JS. Fonts and images
  are not sized statically; `bench.mjs` measures the full transfer.
- **Render-blocking third-party JS**: third-party classic scripts in `<head>`
  without `async`, `defer` or `type=module`.
- **Third-party requests before essential content**: every third-party fetch the
  initial document and its first-party stylesheets start, except connection
  hints (`preconnect`, `dns-prefetch`). Hosts under `mielenosoitukset.fi`
  (including `cdn2.` and `api.`) are first-party.
- **Essential text in HTML**: the route's fixture text is present in the body
  of the served HTML with scripts, styles and `<noscript>` removed. Judged only
  for routes with `ssr: true`; for the others it is reported as information.
- Information only: redirects followed, HTML size, render-blocking resources.

Regressions (`--compare`): a value that was within budget and is now over, a
value already over budget that grew by more than the tolerance in
`budgets.config.json`, server-rendered text that disappeared, or a measurement
that errors or disappears. The candidate's harness measures both builds.

`node scripts/perf/budgets.mjs --refresh-external` refetches the pinned
cross-origin sizes (one request per second) after a vendor version changes.

## Plug-in checks (`checks/*.mjs`)

Other lanes add checks as files, not by editing `budgets.mjs`. A plug-in is an
ES module in `scripts/perf/checks/`:

```js
export const needsBrowser = false; // true: CI installs Chromium (playwright-core from scripts/perf)

/** Runs once against the local stack. Throwing records an error result. */
export default async function check(ctx) {
  // ctx.baseUrl      local React host, e.g. http://127.0.0.1:41234
  // ctx.apiUrl       fixture public API the host and the browser use, e.g. http://127.0.0.1:41233/api
  // ctx.pageOrigin   https://mielenosoitukset.fi (absolute URLs in the HTML)
  // ctx.instances    [{ path, label, route: { route, page_type, TTFB, LCP, INP, CLS, ssr } }]
  // ctx.resourceBudgets, ctx.acceptance   parsed definitions
  // ctx.manifest     Vite client manifest; ctx.appRoot, ctx.repoRoot
  // ctx.compression  { algorithm, level }; ctx.compressedSizes(buffer) -> { raw, gzip, br }
  return {
    check: 'bundle',            // defaults to the file name
    results: [{
      route: '/demonstrations', path: '/demonstrations', label: 'all',
      metric: 'route_chunk_kib', value: 12.3, unit: 'KiB',   // or 'count', 'ms', 'score', 'boolean'
      budget: 30,               // from the definitions, or null for information
      status: 'pass',           // 'pass' | 'fail' | 'info' | 'error'
      detail: {},               // optional, JSON
    }],
  };
}
```

Plug-in results appear in the summary, count for `--enforce`, and take part in
`--compare` (by `check`, `path` and `metric`). A plug-in must not hard-code a
budget value that belongs in the definitions; propose it for
`acceptance-criteria.yaml` instead. Lab timings from a CI runner are noisy:
calibrate over at least 10 runs before turning one into a pass/fail check.

### Checks in this folder

- `checks/cls.mjs` (lane cls): cumulative layout shift of every route instance
  at 390x844 and 1440x900, the median of three loads, against the route's CLS
  budget (`cls_mobile`, `cls_desktop`). Listing routes also submit a search
  (`cls_filter_<profile>`). There is no throttling: fixture API answers arrive
  after 700 ms (900 ms while filtering) and images after 1.2 s, so late content
  always lands after the first paint, as on a slow phone. Google Fonts and every
  other third-party request are blocked, so font-swap shifts are not covered.
  Attribution and throttled traces against a real build:
  `docs/performance/velocity/cls-attribution.md`.

## Definitions guard

`python scripts/perf/definitions_guard.py --base <commit>` (CI uses `HEAD^1`;
its tests: `python -m unittest scripts/perf/test_definitions_guard.py`). It
compares `HEAD` with the base commit and never reads the working tree, so
commit a change before checking it.

- **Always fails:** a change that loosens a target. That means raising a
  target, removing a target, metric, route or file, lowering `min_samples`,
  changing a route's `ssr` flag to anything but `true`, or changing
  `routes_file` (route targets are compared in the file the base names). Only
  the maintainer approves it (the header of `acceptance-criteria.yaml`), by
  merging past the red check herself. Agents do not arm auto-merge on such a
  pull request.
- **Always fails, "refused":** a definition file in a form the guard (YAML
  1.1) and the harness (YAML 1.2) could read differently. A value either
  reads as a non-string must be a plain decimal, `true`, `false` or a null,
  with no anchors, aliases, tags, `<<` merge keys, directives or duplicate
  keys. `lib/definitions.mjs` refuses the same forms. So is a symlink or
  submodule at, under or above `scripts/perf/` or a definition file.
- **Fails unless `docs/performance/velocity/decision-log.md` gains a new dated
  entry** (`- **YYYY-MM-DD: ...**`): any other change to the definitions (the
  measurement block, a route's `page_type`, an added key or route; a new
  target number is stricter and passes), or any change to a protected
  harness file. That means every file under `scripts/perf/` except this
  README, whatever its name or type (scripts, plug-ins, tests, configs,
  dependency files, `.npmrc`), the protocol and the workflow. Added, edited,
  deleted and renamed files and mode changes all count; a renamed file
  counts under its old path too. Rewording or replacing an existing entry
  does not count.

CI runs the base commit's copy of the guard, so a change that edits the guard
is still judged by the guard it replaces. It runs first in its job, before any
code from the change, with the base, the parser version and the interpreter
chosen inside that one step; the guard's own tests run in a separate job.
The `status:` subtree is free to
change. The repository has no CODEOWNERS file by maintainer decision, so this
check is the protection.

## CI

`.github/workflows/perf.yml` runs the guard (`perf-definitions`), its tests
(`perf-guard-tests`) and the budget check (`perf-budgets`) on every pull
request and merge group, on GitHub-hosted runners. None is a required check
yet; the budget job's summary is in the run's step summary and its JSON in
the `perf-budgets` artifact.
