#!/usr/bin/env node
// VELOCITY deterministic budget checks. See scripts/perf/README.md.
//
// Serves a built checkout through the real React host with fixture data, reads
// each route's HTML and sizes the resources it makes the browser fetch for the
// initial view. Budgets come only from docs/performance/velocity.
//
//   node scripts/perf/budgets.mjs [--app-root DIR] [--out FILE] [--summary FILE]
//                                 [--compare BASE.json] [--enforce]
//   node scripts/perf/budgets.mjs --refresh-external   (network; updates external-assets.json)
//   node scripts/perf/budgets.mjs --needs-browser      (exit 0 if a plug-in check needs Chromium)
//
// Exit: 0 ok, 1 regression (--compare) or budget failure (--enforce), 2 harness error.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, writeFileSync, mkdirSync } from 'node:fs';
import { constants } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { loadDefinitions, repoRoot, routeInstances } from './lib/definitions.mjs';
import { compressedSizes, cssImports, documentResources, manifestImports, party, servedText } from './lib/resources.mjs';
import { FIXTURE_MARK, startStack } from './fixtures/stack.mjs';

const here = join(repoRoot, 'scripts/perf');
const PAGE_ORIGIN = 'https://mielenosoitukset.fi';
const BROWSER_UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36';

const { values: args } = parseArgs({ options: {
  'app-root': { type: 'string', default: repoRoot },
  out: { type: 'string' },
  summary: { type: 'string' },
  compare: { type: 'string' },
  enforce: { type: 'boolean', default: false },
  'refresh-external': { type: 'boolean', default: false },
  'needs-browser': { type: 'boolean', default: false },
} });

const config = JSON.parse(readFileSync(join(here, 'budgets.config.json'), 'utf8'));
const externalPath = join(here, config.external_assets_file);
const kib = bytes => Math.round(bytes / 1024 * 10) / 10;

async function loadPlugins() {
  const dir = join(here, 'checks');
  if (!existsSync(dir)) return [];
  const files = readdirSync(dir).filter(name => name.endsWith('.mjs')).sort();
  return Promise.all(files.map(async name => ({ name: name.replace(/\.mjs$/, ''), module: await import(pathToFileURL(join(dir, name))) })));
}

if (args['needs-browser']) {
  process.exit((await loadPlugins()).some(plugin => plugin.module.needsBrowser) ? 0 : 1);
}

// A SIGTERM, SIGINT or SIGHUP sent to the harness alone must not leave the
// fixture host running: 'exit' handlers do not run when a signal ends Node. A
// listener replaces Node's default exit on these signals, so this one stops
// the stack and then exits itself, with the usual 128 + signal number.
let activeStack = null;
let stopping = false;
for (const signal of ['SIGTERM', 'SIGINT', 'SIGHUP']) {
  process.on(signal, () => {
    if (stopping) return;
    stopping = true;
    Promise.resolve(activeStack?.stop()).catch(() => {}).finally(() => process.exit(128 + constants.signals[signal]));
  });
}

/** sha256 per CDN vendor file, as pinned in scripts/upload_vendor_assets.py. */
function vendorHashes() {
  const hashes = new Map();
  let prefix = null;
  let file = null;
  for (const line of readFileSync(join(repoRoot, 'scripts/upload_vendor_assets.py'), 'utf8').split('\n')) {
    const key = /^\s*"([^"]+)":\s*\{\s*$/.exec(line);
    if (key) { if (key[1].startsWith('vendor/')) prefix = key[1]; else file = key[1]; continue; }
    const sha = /"sha256":\s*"([0-9a-f]{64})"/.exec(line);
    if (sha && prefix && file) hashes.set(`${prefix}/${file}`, sha[1]);
  }
  return hashes;
}

function gitCommit(root) {
  try { return execFileSync('git', ['-C', root, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(); }
  catch { return null; }
}

async function measure(appRoot) {
  const definitions = loadDefinitions();
  const instances = routeInstances(definitions.routes, config.routes);
  const manifest = JSON.parse(readFileSync(join(appRoot, 'frontend/dist/client/.vite/manifest.json'), 'utf8'));
  const imports = manifestImports(manifest);
  const external = existsSync(externalPath) ? JSON.parse(readFileSync(externalPath, 'utf8')).assets : {};
  const stack = await startStack({ appRoot, repoRoot });
  activeStack = stack;
  const local = new Map();
  const localUrl = url => `${stack.baseUrl}${new URL(url).pathname}${new URL(url).search}`;
  async function localBody(url) {
    if (!local.has(url)) {
      local.set(url, (async () => {
        const response = await fetch(localUrl(url));
        if (!response.ok) throw new Error(`${response.status} for ${url} on the local stack`);
        return Buffer.from(await response.arrayBuffer());
      })());
    }
    return local.get(url);
  }

  async function expand(found) {
    const resources = new Map();
    const queue = [...found];
    while (queue.length) {
      const resource = queue.shift();
      const existing = resources.get(resource.url);
      if (existing) { existing.renderBlocking ||= resource.renderBlocking; continue; }
      const where = party(resource.url, PAGE_ORIGIN, config.first_party_domains);
      const entry = { ...resource, party: where, size: null, sizeSource: null };
      resources.set(resource.url, entry);
      if (where === 'same-origin' && ['js', 'css'].includes(resource.kind)) {
        const body = await localBody(resource.url);
        entry.size = compressedSizes(body, config.compression.level);
        entry.sizeSource = 'local-build';
        if (resource.kind === 'css') {
          for (const imported of cssImports(body.toString('utf8'), resource.url)) {
            queue.push({ url: imported.url, kind: 'css', via: `@import from ${new URL(resource.url).pathname}`,
              renderBlocking: resource.renderBlocking, inHead: resource.inHead });
          }
        }
        const path = new URL(resource.url).pathname;
        if (resource.kind === 'js' && path.startsWith('/app-assets/')) {
          for (const file of imports(path.slice('/app-assets/'.length))) {
            queue.push({ url: new URL(`/app-assets/${file}`, PAGE_ORIGIN).href, kind: 'js', via: `static import of ${path}`,
              renderBlocking: false, inHead: resource.inHead });
          }
        }
      } else if (where !== 'same-origin' && ['js', 'css'].includes(resource.kind)) {
        const pinned = external[resource.url];
        if (pinned) {
          entry.size = { raw: pinned.raw, gzip: pinned.gzip, br: pinned.br };
          entry.sizeSource = 'external-assets.json';
          for (const imported of pinned.imports ?? []) {
            queue.push({ url: imported, kind: 'css', via: `@import from ${resource.url}`,
              renderBlocking: resource.renderBlocking, inHead: resource.inHead });
          }
        }
      }
    }
    return [...resources.values()];
  }

  const results = [];
  const pages = [];
  try {
    for (const instance of instances) {
      const { route } = instance;
      const row = (metric, value, unit, budget, status, detail) => results.push({
        check: 'core', route: route.route, page_type: route.page_type, path: instance.path, label: instance.label,
        metric, value, unit, budget, status, ...(detail ? { detail } : {}) });
      // Same-origin redirects are followed, as a browser would; each one is a
      // round trip before the first byte of the page, so they are reported.
      let target = instance.path;
      const hops = [];
      let response;
      for (;;) {
        response = await fetch(`${stack.baseUrl}${target}`, { redirect: 'manual', headers: { Accept: 'text/html', 'User-Agent': BROWSER_UA } });
        const location = response.headers.get('location');
        if (response.status < 300 || response.status >= 400 || !location || hops.length >= 3) break;
        const next = new URL(location, `${PAGE_ORIGIN}${target}`);
        if (next.origin !== PAGE_ORIGIN) break;
        hops.push(`${response.status} ${next.pathname}${next.search}`);
        target = `${next.pathname}${next.search}`;
      }
      const html = await response.text();
      row('redirects', hops.length, 'count', null, 'info', hops.length ? hops : undefined);
      if (response.status !== 200) {
        row('document_status', response.status, 'http', 200, 'error', `expected 200, got ${response.status}`);
        continue;
      }
      const resources = await expand(documentResources(html, `${PAGE_ORIGIN}${target}`));
      const htmlSize = compressedSizes(Buffer.from(html), config.compression.level);
      const sum = kind => {
        const items = resources.filter(resource => resource.kind === kind);
        const unsized = items.filter(resource => !resource.size).map(resource => resource.url);
        return { bytes: items.reduce((total, resource) => total + (resource.size?.[config.compression.algorithm] ?? 0), 0), unsized };
      };
      const js = sum('js');
      const css = sum('css');
      const thirdParty = resources.filter(resource => resource.party === 'third-party');
      const measured = {
        initial_js_compressed_kib: { value: kib(js.bytes), unit: 'KiB', unsized: js.unsized },
        initial_css_compressed_kib: { value: kib(css.bytes), unit: 'KiB', unsized: css.unsized },
        initial_total_transfer_kib: { value: kib(htmlSize[config.compression.algorithm] + js.bytes + css.bytes), unit: 'KiB',
          unsized: [...js.unsized, ...css.unsized], detail: config.total_transfer_scope },
        render_blocking_third_party_js: { value: thirdParty.filter(resource => resource.kind === 'js' && resource.renderBlocking).length, unit: 'count',
          unsized: [], detail: thirdParty.filter(resource => resource.kind === 'js' && resource.renderBlocking).map(resource => resource.url) },
        third_party_requests_before_essential_content: { value: thirdParty.length, unit: 'count', unsized: [],
          detail: thirdParty.map(resource => resource.url) },
      };
      for (const [metric, budget] of Object.entries(definitions.resourceBudgets)) {
        const value = measured[metric];
        if (!value) { row(metric, null, null, budget, 'error', 'no measurement implemented for this budget'); continue; }
        const status = value.unsized.length ? 'error' : value.value <= budget ? 'pass' : 'fail';
        row(metric, value.value, value.unit, budget, status,
          value.unsized.length ? { unsized: value.unsized } : value.detail && (Array.isArray(value.detail) ? value.detail.length : true) ? value.detail : undefined);
      }
      const text = servedText(html);
      const expected = instance.essential_text ?? [FIXTURE_MARK];
      const missing = expected.filter(snippet => !text.includes(snippet));
      const ssr = route.ssr === true;
      row('essential_text_in_html', missing.length === 0, 'boolean', ssr ? true : null, ssr ? (missing.length ? 'fail' : 'pass') : 'info',
        missing.length ? { missing, ssr: route.ssr } : { ssr: route.ssr });
      row('html_compressed_kib', kib(htmlSize[config.compression.algorithm]), 'KiB', null, 'info');
      const blocking = resources.filter(resource => resource.renderBlocking).map(resource => resource.url.replace(PAGE_ORIGIN, ''));
      row('render_blocking_resources', blocking.length, 'count', null, 'info', blocking);
      pages.push({ path: instance.path, label: instance.label, route: route.route, resources: resources.map(resource => ({
        url: resource.url.replace(PAGE_ORIGIN, ''), kind: resource.kind, via: resource.via, party: resource.party,
        render_blocking: resource.renderBlocking, bytes: resource.size, size_source: resource.sizeSource })) });
    }
    for (const plugin of await loadPlugins()) {
      try {
        const output = await plugin.module.default({
          repoRoot, appRoot, baseUrl: stack.baseUrl, apiUrl: stack.apiUrl, pageOrigin: PAGE_ORIGIN, instances,
          resourceBudgets: definitions.resourceBudgets, acceptance: definitions.acceptance, manifest,
          compression: config.compression, compressedSizes,
        });
        for (const result of output?.results ?? []) results.push({ check: output.check ?? plugin.name, ...result });
      } catch (error) {
        results.push({ check: plugin.name, metric: 'plugin', status: 'error', detail: String(error?.stack ?? error) });
      }
    }
  } finally {
    await stack.stop();
    activeStack = null;
  }
  return {
    schema: 'moso-perf-budgets/1',
    generated_at: new Date().toISOString(),
    app_commit: gitCommit(appRoot),
    harness_commit: gitCommit(repoRoot),
    node: process.version,
    compression: config.compression,
    first_party_domains: config.first_party_domains,
    results,
    pages,
  };
}

async function refreshExternal() {
  const report = await measure(args['app-root']);
  const urls = new Set();
  for (const page of report.pages) {
    for (const resource of page.resources) {
      if (resource.party !== 'same-origin' && ['js', 'css'].includes(resource.kind)) urls.add(new URL(resource.url, PAGE_ORIGIN).href);
    }
  }
  const pinnedHashes = vendorHashes();
  const assets = {};
  const queue = [...urls].sort();
  while (queue.length) {
    const url = queue.shift();
    if (assets[url]) continue;
    // Ordinary single fetches, one per second.
    await new Promise(done => setTimeout(done, 1000));
    const response = await fetch(url, { headers: { 'User-Agent': BROWSER_UA, Accept: '*/*', 'Accept-Encoding': 'identity' } });
    if (!response.ok) throw new Error(`${response.status} for ${url}`);
    const body = Buffer.from(await response.arrayBuffer());
    const sha256 = createHash('sha256').update(body).digest('hex');
    const vendorKey = new URL(url).hostname.startsWith('cdn2.') ? new URL(url).pathname.replace(/^\//, '') : null;
    const expected = vendorKey ? pinnedHashes.get(vendorKey) : undefined;
    if (expected && expected !== sha256) throw new Error(`${url} does not match the sha256 pinned in upload_vendor_assets.py`);
    const sizes = compressedSizes(body, config.compression.level);
    const contentType = response.headers.get('content-type') ?? '';
    const imports = contentType.includes('css') ? cssImports(body.toString('utf8'), url).map(item => item.url) : [];
    queue.push(...imports);
    assets[url] = { sha256, raw: sizes.raw, gzip: sizes.gzip, br: sizes.br, content_type: contentType,
      verified_against: expected ? 'scripts/upload_vendor_assets.py' : null, ...(imports.length ? { imports } : {}) };
  }
  writeFileSync(externalPath, `${JSON.stringify({
    _comment: 'Pinned sizes of cross-origin CSS/JS the public pages load. Regenerate with node scripts/perf/budgets.mjs --refresh-external. Google Fonts CSS varies by user agent; sizes are for the Chrome UA in budgets.mjs.',
    fetched_at: new Date().toISOString(), compression: config.compression, assets }, null, 2)}\n`);
  console.log(`Pinned ${Object.keys(assets).length} external assets in ${externalPath}`);
}

function compare(base, head) {
  const key = result => `${result.check}|${result.path}|${result.metric}`;
  const before = new Map(base.results.map(result => [key(result), result]));
  const regressions = [];
  for (const result of head.results) {
    const old = before.get(key(result));
    before.delete(key(result));
    if (!old) continue;
    if (result.status === 'error' && old.status !== 'error') {
      regressions.push({ ...result, reason: 'measurement error (base measured fine)' });
    } else if (typeof result.value === 'number' && typeof old.value === 'number' && result.budget != null) {
      const tolerance = result.unit === 'KiB' ? config.regression.bytes_tolerance_kib : config.regression.count_tolerance;
      if (old.value <= result.budget && result.value > result.budget) {
        regressions.push({ ...result, base: old.value, reason: 'was within budget, now over' });
      } else if (result.value > result.budget && result.value - old.value > tolerance) {
        regressions.push({ ...result, base: old.value, reason: `grew by more than ${tolerance} ${result.unit} while over budget` });
      }
    } else if (result.unit === 'boolean' && result.budget === true && old.value === true && result.value !== true) {
      regressions.push({ ...result, base: old.value, reason: 'essential text no longer server-rendered' });
    }
  }
  for (const missing of before.values()) {
    if (missing.check === 'core' || missing.status !== 'info') regressions.push({ ...missing, reason: 'measurement missing in candidate' });
  }
  return regressions;
}

function summary(report, regressions) {
  const lines = [`### VELOCITY budget check`, '',
    `App commit \`${report.app_commit?.slice(0, 12) ?? 'unknown'}\`, compression ${report.compression.algorithm} level ${report.compression.level}. ` +
    'Budgets from `docs/performance/velocity/acceptance-criteria.yaml`. Fixture data on a local stack; see `scripts/perf/README.md`.', ''];
  const metrics = ['initial_js_compressed_kib', 'initial_css_compressed_kib', 'initial_total_transfer_kib',
    'render_blocking_third_party_js', 'third_party_requests_before_essential_content', 'essential_text_in_html'];
  const headers = ['JS KiB', 'CSS KiB', 'Total KiB', 'Blocking 3p JS', '3p before content', 'SSR text'];
  lines.push(`| Route | Path | ${headers.join(' | ')} |`, `| --- | --- | ${headers.map(() => '---:').join(' | ')} |`);
  const byPath = new Map();
  for (const result of report.results.filter(result => result.check === 'core')) {
    if (!byPath.has(result.path)) byPath.set(result.path, { route: result.route, cells: {} });
    byPath.get(result.path).cells[result.metric] = result;
  }
  const cell = result => {
    if (!result) return '–';
    const mark = result.status === 'fail' ? ' ❌' : result.status === 'error' ? ' ⚠️' : '';
    const value = result.unit === 'boolean' ? (result.value ? 'yes' : 'no') : result.value;
    return `${value}${result.budget != null && result.unit !== 'boolean' ? ` / ${result.budget}` : ''}${mark}`;
  };
  for (const [path, { route, cells }] of byPath) {
    lines.push(`| \`${route}\` | \`${path}\` | ${metrics.map(metric => cell(cells[metric])).join(' | ')} |`);
  }
  const plugins = report.results.filter(result => result.check !== 'core');
  if (plugins.length) {
    lines.push('', '#### Plug-in checks', '', '| Check | Path | Metric | Value | Budget | Status |', '| --- | --- | --- | ---: | ---: | --- |');
    for (const result of plugins) lines.push(`| ${result.check} | ${result.path ?? ''} | ${result.metric} | ${result.value ?? ''} | ${result.budget ?? ''} | ${result.status} |`);
  }
  const thirdParty = new Set(report.pages.flatMap(page => page.resources.filter(resource => resource.party === 'third-party').map(resource => resource.url)));
  if (thirdParty.size) lines.push('', `Third-party requests from the initial document: ${[...thirdParty].map(url => `\`${url}\``).join(', ')}`);
  const errors = report.results.filter(result => result.status === 'error');
  if (errors.length) lines.push('', `⚠️ ${errors.length} measurement errors: ${errors.slice(0, 5).map(result => `${result.path ?? result.check} ${result.metric}: ${JSON.stringify(result.detail)}`).join('; ')}`);
  if (regressions) {
    lines.push('', regressions.length ? `#### ❌ ${regressions.length} regressions against the base commit` : '#### No regressions against the base commit');
    for (const regression of regressions) {
      lines.push(`- \`${regression.path ?? regression.check}\` ${regression.metric}: ${regression.base ?? '–'} → ${regression.value} (budget ${regression.budget ?? '–'}): ${regression.reason}`);
    }
  }
  return `${lines.join('\n')}\n`;
}

try {
  if (args['refresh-external']) {
    await refreshExternal();
    process.exit(0);
  }
  const report = await measure(resolve(args['app-root']));
  const regressions = args.compare ? compare(JSON.parse(readFileSync(args.compare, 'utf8')), report) : null;
  if (regressions) report.regressions = regressions;
  if (args.out) { mkdirSync(dirname(resolve(args.out)), { recursive: true }); writeFileSync(args.out, `${JSON.stringify(report, null, 2)}\n`); }
  const text = summary(report, regressions);
  if (args.summary) writeFileSync(args.summary, text, { flag: 'a' });
  process.stdout.write(text);
  const errors = report.results.filter(result => result.status === 'error');
  if (errors.length) process.exit(2);
  if (regressions?.length) process.exit(1);
  if (args.enforce && report.results.some(result => result.status === 'fail')) process.exit(1);
} catch (error) {
  console.error(error?.stack ?? error);
  process.exit(2);
}
