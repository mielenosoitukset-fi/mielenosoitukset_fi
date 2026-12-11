# LCP tail lab harness

Scripts behind `docs/performance/velocity/lcp-tail.md`. They need
`playwright-core` 1.63 with its Chromium and WebKit builds (for example
`npm i playwright-core@1.63.0` in a scratch directory). Keep work files and
results outside the repository.

**No run touches production.** The bench serves the page and everything it
loads from a local mirror; Chromium resolves the production host names to
`127.0.0.1` and nothing else.

## Scripts

- `stop_semantics.mjs [out.json]`: local synthetic page on `127.0.0.1`; shows
  which inputs stop new LCP entries in Chromium and WebKit. No network access.
- `mirror_server.mjs <mirror-dir> <cert.pem> <key.pem>`: HTTP/2 server on
  `127.0.0.1:9443-9445` (`MIRROR_PORT` moves the base) that serves
  `<mirror-dir>/<host>/<path>` with production-like cache headers and Brotli
  for text, and logs every miss as `404 <host><path>`. Only the four mirrored
  hosts are served; a malformed path gets 400.
- The Google Fonts mirror is made once by a private lab helper that is not in
  this repository. It requests the three stylesheets the frozen page uses
  (Inter; Montserrat; Montserrat with Roboto), keeps the latin and latin-ext
  woff2 files they name, stores each stylesheet under
  `fonts.googleapis.com/_css/` with a `map.json` from the request path and
  query to that file, and stores the fonts under `fonts.gstatic.com/s/...`.
  It reads a response only when the status is OK, the content type is the
  expected one and the body stays under a size cap (256 KB for a stylesheet,
  1 MB for a font), and writes only woff2 files with the expected path and
  signature. `mirror_server.mjs` needs only the resulting directories.
- `arms.mjs <worker> <nworkers> <reps> <profiles> <arms> <out.jsonl>`: loads
  of `/demonstrations` per profile and arm (see the header for arms and
  profiles). The document is the frozen production page, fulfilled in-process
  with a modelled TTFB; every subresource comes from the mirror through
  DevTools network throttling. A response from anywhere but `127.0.0.1` fails
  the run. `WARM=1` loads the page twice in one context (it does not yet
  measure a warm cache: Playwright disables the HTTP cache while request
  routing is on); `JOURNEY=scroll` makes touch scrolls from one second after
  first paint. `REP_START` continues a series
  in a later job with the same arm rotation, and `DEADLINE_MIN` stops starting
  runs after that many minutes, so a job ends before a lab queue's limit; the
  bench also exits at once on `SIGTERM`. Each raw row records host-load
  fields, which `label.py` turns into labels.
- `label.py <runs dir> <out prefix>`: drops the host fields from the raw rows,
  labels each run and cell VALID or PROVISIONAL, and writes the published
  `<prefix>.jsonl` and `<prefix>-summary.json`. A run is PROVISIONAL when the
  host was busier than the lab limit or other browsers shared it; a
  cell is VALID when at most one run in ten is PROVISIONAL, and a difference
  is VALID only when both cells are.
- `analyze.py <out.jsonl> [summary.json]`: p50/p75/p95/max per profile and
  arm, the median LCP sub-parts, and a bootstrap 95% interval of the median
  difference against `base`.

## Work directory

- `frozen/demonstrations.html`: the production page, saved once.
- `mirror/mielenosoitukset.fi/static`: `mielenosoitukset_fi/static` at the
  deployed commit.
- `mirror/mielenosoitukset.fi/app-assets`: `frontend/dist/client` from
  `npm run app:build` at the deployed commit; its hashed file names must
  match the ones in the frozen page.
- `mirror/cdn2.mielenosoitukset.fi/vendor/...`: `web-vitals` 6.2.2
  `dist/web-vitals.iife.js` and `bootstrap` 5.3.0 `dist/css/bootstrap.min.css`
  from npm (check the web-vitals SHA-256 against `tests/test_web_vitals.py`).
- `mirror/cdn2.mielenosoitukset.fi/DEM/`: the card pictures the frozen page
  uses, copied once under the production testing protocol (gate and
  ledger), `DEM/w800/` 800 px JPEG copies of the uploaded originals for the
  `resized` arms, and
  `DEM/v1/demo_pics-60809/w800.webp` for `upfirst_webp`, made with
  `encode_variants` from `mielenosoitukset_fi/utils/image_variants.py` once
  that module is available (draft pull request).
- `mirror/fonts.googleapis.com`, `mirror/fonts.gstatic.com`: from the private
  font helper described above.
- A self-signed certificate for the four host names, for example
  `openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=velocity-lab -addext "subjectAltName=DNS:mielenosoitukset.fi,DNS:cdn2.mielenosoitukset.fi,DNS:fonts.googleapis.com,DNS:fonts.gstatic.com" -keyout lab-key.pem -out lab-cert.pem`.

Run a one-repetition smoke first and check that rows have `missing: []` and
the mirror log has no `404` lines.

## Shared lab machine

Run timing work one job at a time, with one browser at a time, in jobs of
about ten minutes, and keep the host below the lab's load limit: the CPU
slowdown is relative to the host, so a busy host inflates every timing.
Publish labels, not host figures.

## Profiles

`mobile` (benchmark-protocol mobile: 150 ms latency, 1.6 Mbit/s, 4× CPU,
effective connection type forced to 4G), `extreme` (400 ms, 400 kbit/s,
6× CPU, 3G), `edge` (800 ms, 128 kbit/s down, 6× CPU, 2G; Chromium read it
back as 3g) and `desktop` (benchmark-protocol desktop: 40 ms, 10 Mbit/s, no
CPU slowdown, 1440×900).

## Limits of the model

- DevTools network emulation shares the bandwidth equally between requests in
  flight and ignores request priority and connections. It therefore
  understates `fetchpriority` and exaggerates the cost of every extra
  concurrent download.
- `route.fulfill` bypasses network emulation, so the document's TTFB is
  modelled as 3 × latency plus the gzipped HTML at the profile's bandwidth.
  Nothing else is fulfilled in-process.
- The effective connection type is forced with
  `--force-effective-connection-type`, because Chromium's lazy-load distance
  depends on it and emulation alone does not change it.
- Chromium's local-network-access checks are turned off for the run, because
  the fulfilled document counts as public and its subresources come from
  loopback.
