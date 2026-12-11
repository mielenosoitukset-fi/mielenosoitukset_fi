#!/usr/bin/env node
// VELOCITY competitor benchmark: the same visitor journeys on every site in
// sites.json, under the mission harness's lab conditions.
//
//   node scripts/perf/competitors/journeys.mjs --verify          # one quick pass, no throttling, no file
//   node scripts/perf/competitors/journeys.mjs                   # full run (conditions' runs, both profiles)
//   node scripts/perf/competitors/journeys.mjs --runs 2 --sites hel,turku --steps detail
//
// Conditions, collector and statistics come from the mission harness
// (scripts/perf/bench.config.json, lib/collector.mjs, lib/stats.mjs) when it is
// on this branch, otherwise from the fallback copies next to this file. Each
// result records which ones ran and their SHA-256.
//
// Politeness: ordinary page loads only, at most one navigation per host every
// min_navigation_interval_ms_per_host (2 s), sites interleaved so each host sees
// long gaps; no forms, no logins. The only click is a consent banner's "decline
// non-essential" button, after the cold measurement, so the warm visit is a
// returning visitor who declined. Nothing is ever accepted.
import { createHash } from 'node:crypto';
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { chromium } from 'playwright-core';

const here = dirname(fileURLToPath(import.meta.url));
const harness = join(here, '..');
const repoRoot = join(here, '../../..');
const pick = (harnessFile, fallback) => (existsSync(join(harness, harnessFile)) ? join(harness, harnessFile) : join(here, fallback));
const conditionsFile = pick('bench.config.json', 'conditions.json');
const collectorFile = pick('lib/collector.mjs', 'collector-mirror.mjs');
const statsFile = pick('lib/stats.mjs', 'stats-mirror.mjs');
const { collectorScript, readPage, webVitalsVersion } = await import(pathToFileURL(collectorFile));
const { describe, medianDifference } = await import(pathToFileURL(statsFile));
const conditions = JSON.parse(readFileSync(conditionsFile, 'utf8'));
const sitesConfig = JSON.parse(readFileSync(join(here, 'sites.json'), 'utf8'));
const sha = file => createHash('sha256').update(readFileSync(file)).digest('hex');

const { values: args } = parseArgs({ options: {
  runs: { type: 'string', default: String(conditions.runs) },
  profiles: { type: 'string', default: Object.keys(conditions.profiles).join(',') },
  sites: { type: 'string', default: sitesConfig.sites.map(site => site.id).join(',') },
  steps: { type: 'string', default: sitesConfig.steps.join(',') },
  'out-dir': { type: 'string', default: join(repoRoot, 'docs/performance/velocity/benchmark-results/competitors') },
  label: { type: 'string', default: 'lab' },
  out: { type: 'string' },
  'run-offset': { type: 'string', default: '0' },
  summarize: { type: 'string' },
  verify: { type: 'boolean', default: false },
} });

const BASELINE = 'mielenosoitukset';
const COMPARED = ['ttfb', 'fcp', 'lcp', 'essential_ms', 'cls', 'tbt', 'transfer_kib', 'request_count'];
const kib = bytes => Math.round(bytes / 1024 * 10) / 10;
const helsinki = iso => `${new Date(iso).toLocaleString('sv-SE', { timeZone: 'Europe/Helsinki' })} Europe/Helsinki`;
const sleep = ms => new Promise(done => setTimeout(done, ms));
const BLOCK_TITLE = /just a moment|pieni hetki|attention required|access denied|verify you are human|are you a robot/i;
// Exact wording of "decline non-essential" buttons; anything else is left alone.
const DECLINE = /^(hylkää kaikki|hylkää|kiellä|kieltäydy|vain välttämättömät( evästeet)?|salli vain välttämättömät( evästeet)?|hyväksy vain välttämättömät( evästeet)?|käytä vain välttämättömiä evästeitä|reject all|decline( all)?|only necessary( cookies)?|use necessary cookies only)$/i;

/** First frame in which the event's heading text is visible (paint-time proxy). */
function essentialScript(needle) {
  return `(() => {
const needle = ${JSON.stringify(needle.toLowerCase())};
const out = window.__mosoEssential = { needle, dom_ms: null, frame_ms: null };
const candidates = new Set();
const skip = /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TITLE|META|HEAD)$/;
let scheduled = false;
const consider = node => {
  if (!node) return;
  if (node.nodeType === 3) { if (node.data && node.data.toLowerCase().includes(needle)) candidates.add(node.parentElement); return; }
  if (node.nodeType !== 1 || skip.test(node.tagName)) return;
  const text = node.textContent;
  if (!text || !text.toLowerCase().includes(needle)) return;
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  for (let t = walker.nextNode(); t; t = walker.nextNode()) if (t.data.toLowerCase().includes(needle)) candidates.add(t.parentElement);
};
const check = () => {
  scheduled = false;
  for (const el of candidates) {
    if (!el || !el.isConnected || el.closest('head,script,style,noscript,template')) { candidates.delete(el); continue; }
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && (!el.checkVisibility || el.checkVisibility({ opacityProperty: true, visibilityProperty: true }))) {
      out.frame_ms = performance.now(); observer.disconnect(); return;
    }
  }
  if (candidates.size) schedule();
};
// requestAnimationFrame does not run while rendering is blocked, so the first
// frame that sees the text visible is the frame that paints it.
const schedule = () => { if (!scheduled && out.frame_ms == null) { scheduled = true; requestAnimationFrame(check); } };
const observer = new MutationObserver(records => {
  for (const record of records) {
    if (record.type === 'characterData') consider(record.target); else for (const node of record.addedNodes) consider(node);
  }
  if (candidates.size) { if (out.dom_ms == null) out.dom_ms = performance.now(); schedule(); }
});
observer.observe(document, { childList: true, subtree: true, characterData: true });
})();`;
}

function party(url) {
  const host = new URL(url).hostname;
  return conditions.first_party_domains.some(domain => host === domain || host.endsWith(`.${domain}`)) ? 'first' : 'third';
}

/** Network accounting from the DevTools protocol, as in the mission harness. */
function networkTracker(cdp) {
  let requests = new Map();
  cdp.on('Network.requestWillBeSent', event => {
    if (event.request.url.startsWith('data:')) return;
    const previous = requests.get(event.requestId);
    requests.set(event.requestId, { url: event.request.url, type: event.type ?? 'Other', bytes: 0, done: false,
      failed: false, cached: false, redirects: (previous?.redirects ?? 0) + (event.redirectResponse ? 1 : 0) });
  });
  cdp.on('Network.requestServedFromCache', event => { const request = requests.get(event.requestId); if (request) request.cached = true; });
  cdp.on('Network.responseReceived', event => {
    const request = requests.get(event.requestId);
    if (request && (event.response.fromDiskCache || event.response.fromPrefetchCache || event.response.fromServiceWorker)) request.cached = true;
  });
  cdp.on('Network.loadingFinished', event => {
    const request = requests.get(event.requestId);
    if (request) { request.bytes = event.encodedDataLength; request.done = true; }
  });
  cdp.on('Network.loadingFailed', event => {
    const request = requests.get(event.requestId);
    if (request) { request.failed = true; request.blocked = event.blockedReason ?? null; }
  });
  return { reset() { requests = new Map(); }, snapshot() { return [...requests.values()]; } };
}

/** Same metric definitions as the mission harness's metrics(). */
function metrics(page, network) {
  const perf = page.perf ?? {};
  const fcp = perf.fcp?.value ?? null;
  const lcp = perf.lcp?.value ?? null;
  const blocking = (perf.longTasks ?? []).map(task => {
    if (fcp == null) return 0;
    const end = task.start + task.duration;
    if (end <= fcp) return 0;
    return Math.max(0, end - Math.max(task.start, fcp) - 50);
  });
  const sent = network.filter(request => !request.blocked);
  const byType = { document: 0, script: 0, stylesheet: 0, font: 0, image: 0, fetch: 0, other: 0 };
  for (const request of sent) {
    const type = request.type.toLowerCase();
    const key = type === 'xhr' ? 'fetch' : type in byType ? type : 'other';
    byType[key] += request.bytes;
  }
  const total = Object.values(byType).reduce((sum, value) => sum + value, 0);
  const thirdBeforeLcp = lcp == null ? null
    : page.resources.filter(resource => resource.start < lcp && party(resource.url) === 'third').length;
  return {
    ttfb: perf.ttfb?.value ?? null, ttfb_waiting: perf.ttfb?.waitingDuration ?? null,
    redirect_count: page.navigation?.redirectCount ?? null, redirect_ms: page.navigation?.redirectMs ?? null,
    fcp, lcp, lcp_element: perf.lcp?.element ?? null,
    lcp_resource_load_delay: perf.lcp?.resourceLoadDelay ?? null, lcp_element_render_delay: perf.lcp?.elementRenderDelay ?? null,
    cls: perf.cls?.value ?? 0, cls_largest_target: perf.cls?.largestShiftTarget ?? null,
    tbt: Math.round(blocking.reduce((sum, value) => sum + value, 0)),
    long_task_count: (perf.longTasks ?? []).length,
    transfer_kib: kib(total),
    ...Object.fromEntries(Object.entries(byType).map(([key, value]) => [`transfer_${key}_kib`, kib(value)])),
    request_count: sent.length,
    cached_requests: sent.filter(request => request.cached).length,
    blocked_requests: network.length - sent.length,
    third_party_requests_before_lcp: thirdBeforeLcp,
    render_blocking_count: page.resources.filter(resource => resource.renderBlocking === 'blocking').length,
  };
}

const lastNavigation = new Map();
async function pace(url) {
  const host = new URL(url).hostname;
  const interval = Math.max(sitesConfig.min_navigation_interval_ms_per_host, conditions.min_navigation_interval_ms ?? 0);
  const wait = (lastNavigation.get(host) ?? 0) + interval - Date.now();
  if (wait > 0) await sleep(wait);
  lastNavigation.set(host, Date.now());
}

async function measure(page, tracker, url) {
  const { observation } = conditions;
  tracker.reset();
  await pace(url);
  const response = await page.goto(url, { waitUntil: 'load', timeout: observation.max_ms });
  await page.waitForLoadState('networkidle', { timeout: observation.network_idle_timeout_ms }).catch(() => {});
  await page.waitForTimeout(observation.after_load_quiet_ms);
  const data = await page.evaluate(readPage);
  const essential = await page.evaluate(() => window.__mosoEssential ?? null);
  const title = await page.title().catch(() => '');
  const status = response?.status() ?? null;
  const mitigated = response ? (await response.allHeaders().catch(() => ({})))['cf-mitigated'] ?? null : null;
  const blocked = status >= 400 || BLOCK_TITLE.test(title) || mitigated ? `status ${status}${mitigated ? `, cf-mitigated ${mitigated}` : ''}, title "${title.slice(0, 60)}"` : null;
  return {
    status, final_url: data.url, title: title.slice(0, 120), blocked,
    essential_ms: essential?.frame_ms ?? null, essential_dom_ms: essential?.dom_ms ?? null,
    essential_found: essential ? essential.frame_ms != null : null,
    ...metrics(data, tracker.snapshot()),
  };
}

async function declineConsent(page) {
  for (const frame of page.frames()) {
    const buttons = frame.locator('button, [role=button], a[role=button], input[type=button]');
    const count = await buttons.count().catch(() => 0);
    for (let i = 0; i < Math.min(count, 80); i++) {
      const button = buttons.nth(i);
      const text = ((await button.innerText({ timeout: 500 }).catch(() => '')) || (await button.getAttribute('value').catch(() => '')) || '').trim().replace(/\s+/g, ' ');
      if (!DECLINE.test(text) || !(await button.isVisible().catch(() => false))) continue;
      await button.click({ timeout: 3000 }).catch(() => {});
      await page.waitForTimeout(1000);
      return text;
    }
  }
  return null;
}

async function cpuIndex(browser) {
  const page = await browser.newPage();
  const ms = await page.evaluate(() => {
    const start = performance.now();
    let x = 0;
    for (let i = 0; i < 3e7; i++) x = (x + Math.sqrt(i)) % 1e9;
    return Math.round(performance.now() - start + (x < 0 ? 1 : 0));
  });
  await page.close();
  return ms;
}

async function buildSha() {
  try {
    const response = await fetch('https://mielenosoitukset.fi/health', { headers: { 'User-Agent': 'moso-velocity-bench/1' } });
    return (await response.json()).build_sha ?? null;
  } catch { return null; }
}

/** Whether production / is behind a Cloudflare challenge (recorded, never bypassed). */
async function homeChallenge() {
  try {
    const response = await fetch('https://mielenosoitukset.fi/', { redirect: 'manual', headers: { 'User-Agent': conditions.profiles.desktop.user_agent } });
    return { at: new Date().toISOString(), status: response.status, cf_mitigated: response.headers.get('cf-mitigated') };
  } catch (error) { return { at: new Date().toISOString(), error: String(error) }; }
}

async function newMeasuredContext(browser, profile, needle) {
  const context = await browser.newContext({
    viewport: profile.viewport, deviceScaleFactor: profile.device_scale_factor, isMobile: profile.is_mobile,
    hasTouch: profile.has_touch, userAgent: profile.user_agent, locale: 'fi-FI', timezoneId: 'Europe/Helsinki',
  });
  await context.addInitScript(collectorScript());
  if (needle) await context.addInitScript(essentialScript(needle));
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  const tracker = networkTracker(cdp);
  await cdp.send('Network.enable');
  await cdp.send('Network.setBlockedURLs', { urls: conditions.blocked_urls });
  await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: profile.latency_ms,
    downloadThroughput: profile.download_bits_per_s / 8, uploadThroughput: profile.upload_bits_per_s / 8 });
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: profile.cpu_slowdown });
  return { context, page, tracker };
}

export function summarize(samples) {
  const groups = new Map();
  for (const sample of samples) {
    if (sample.error || sample.blocked) continue;
    const key = [sample.site, sample.step, sample.profile, sample.cache].join('|');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(sample);
  }
  const rows = [...groups.entries()].map(([key, list]) => {
    const [site, step, profile, cache] = key.split('|');
    return { site, step, profile, cache, n: list.length,
      metrics: Object.fromEntries(COMPARED.map(name => [name, describe(list.map(sample => sample[name]))])) };
  });
  const comparisons = [];
  for (const row of rows.filter(entry => entry.site !== BASELINE)) {
    const pickValues = (site, name) => samples.filter(sample => !sample.error && !sample.blocked && sample.site === site
      && sample.step === row.step && sample.profile === row.profile && sample.cache === row.cache).map(sample => sample[name]);
    if (!pickValues(BASELINE, 'lcp').length) continue;
    comparisons.push({ baseline: BASELINE, other: row.site, step: row.step, profile: row.profile, cache: row.cache,
      metrics: Object.fromEntries(COMPARED.map(name => [name, medianDifference(pickValues(BASELINE, name), pickValues(row.site, name))])) });
  }
  const outcomes = {};
  for (const sample of samples) {
    const key = [sample.site, sample.step, sample.profile, sample.cache].join('|');
    outcomes[key] ??= { ok: 0, blocked: 0, error: 0 };
    outcomes[key][sample.error ? 'error' : sample.blocked ? 'blocked' : 'ok']++;
  }
  return { rows, comparisons, outcomes, errors: samples.filter(sample => sample.error).length,
    blocked: samples.filter(sample => sample.blocked).length };
}

async function verify(browser, sites, steps) {
  const context = await browser.newContext({ userAgent: conditions.profiles.desktop.user_agent, locale: 'fi-FI',
    timezoneId: 'Europe/Helsinki', viewport: conditions.profiles.desktop.viewport });
  const page = await context.newPage();
  for (const site of sites) {
    for (const step of steps) {
      const url = site.steps[step];
      if (!url) { console.log(`${site.id} ${step}: not measurable: ${site.not_measurable?.[step] ?? 'no URL'}`); continue; }
      await pace(url);
      try {
        const response = await page.goto(url, { waitUntil: 'load', timeout: 45000 });
        await page.waitForTimeout(3000);
        const title = await page.title();
        const found = step === 'detail' && site.essential
          ? await page.evaluate(needle => document.body.innerText.toLowerCase().includes(needle.toLowerCase()), site.essential) : null;
        console.log(`${site.id} ${step}: ${response?.status()} ${page.url() === url ? '' : `-> ${page.url()} `}"${title.slice(0, 70)}"${found == null ? '' : ` essential=${found}`}`);
      } catch (error) {
        console.log(`${site.id} ${step}: ERROR ${String(error.message).split('\n')[0]}`);
      }
    }
  }
  await context.close();
}

const hostLoad = () => { const [l1, l5] = os.loadavg(); return { host_load_1m: Math.round(l1 * 100) / 100, host_load_5m: Math.round(l5 * 100) / 100, host_cpus: os.cpus().length }; };

/** Merge every chunk of a run (<base>.ndjson + <base>.chunks.ndjson) into <base>.json. */
function summarizeBase(base) {
  const lines = file => (existsSync(file) ? readFileSync(file, 'utf8').split('\n').filter(Boolean).map(line => JSON.parse(line)) : []);
  const samples = lines(`${base}.ndjson`);
  const chunks = lines(`${base}.chunks.ndjson`);
  if (!chunks.length) throw new Error(`No chunks in ${base}.chunks.ndjson`);
  const first = chunks[0];
  const loads = samples.map(sample => sample.host_load_1m).filter(Number.isFinite);
  const meta = {
    schema: 'moso-perf-competitors/1',
    started_at: chunks.map(c => c.started_at).sort()[0], finished_at: chunks.map(c => c.finished_at).filter(Boolean).sort().at(-1),
    browser: first.browser, playwright: first.playwright, web_vitals: first.web_vitals, os: first.os, host_cpus: first.host_cpus,
    machine_location: first.machine_location,
    conditions_file: first.conditions_file, conditions_sha256: first.conditions_sha256,
    collector_file: first.collector_file, collector_sha256: first.collector_sha256, stats_file: first.stats_file,
    sites_sha256: [...new Set(chunks.map(c => c.sites_sha256))], runner_sha256: [...new Set(chunks.map(c => c.runner_sha256))],
    runs: new Set(samples.map(sample => sample.run)).size, profiles: [...new Set(samples.map(sample => sample.profile))],
    cache_states: first.cache_states, steps: sitesConfig.steps.filter(step => samples.some(sample => sample.step === step)),
    sites: sitesConfig.sites.map(site => site.id).filter(id => samples.some(sample => sample.site === id)),
    order: first.order, lock: first.lock, load_gate_1m: first.load_gate_1m ?? null, min_navigation_interval_ms_per_host: first.min_navigation_interval_ms_per_host,
    host_load_1m: describe(loads),
    cpu_index_ms: describe(chunks.map(c => c.cpu_index_ms_start)),
    mielenosoitukset_build_sha: [...new Set(chunks.flatMap(c => [c.mielenosoitukset_build_sha_start, c.mielenosoitukset_build_sha_end]))],
    mielenosoitukset_home: chunks.flatMap(c => [c.mielenosoitukset_home_start, c.mielenosoitukset_home_end]).filter(Boolean),
    chunks: chunks.length, chunk_errors: chunks.filter(c => c.error).map(c => ({ started_at: c.started_at, error: c.error })),
  };
  meta.started_helsinki = helsinki(meta.started_at);
  meta.finished_helsinki = meta.finished_at ? helsinki(meta.finished_at) : null;
  const summary = summarize(samples);
  writeFileSync(`${base}.json`, `${JSON.stringify({ meta, summary }, null, 1)}\n`);
  process.stderr.write(`Wrote ${base}.json (${samples.length} samples from ${chunks.length} chunks, ${summary.errors} errors, ${summary.blocked} blocked)\n`);
}

async function main() {
  if (args.summarize) { summarizeBase(args.summarize.replace(/\.(json|ndjson)$/, '')); return; }
  const sites = args.sites.split(',').map(id => {
    const site = sitesConfig.sites.find(entry => entry.id === id);
    if (!site) throw new Error(`Unknown site ${id}`);
    return site;
  });
  const steps = args.steps.split(',');
  const profiles = args.profiles.split(',');
  for (const profile of profiles) if (!conditions.profiles[profile]) throw new Error(`Unknown profile ${profile}`);
  let browser = await chromium.launch();
  if (args.verify) { await verify(browser, sites, steps); await browser.close(); return; }

  // One invocation is one chunk: runs [offset, offset + runs). Chunks of one
  // benchmark share --out and are merged by --summarize.
  const runs = Number(args.runs);
  const offset = Number(args['run-offset']);
  const started = new Date().toISOString();
  const base = args.out ? args.out.replace(/\.(json|ndjson)$/, '') : join(args['out-dir'], `${args.label}-${started.replace(/[:.]/g, '').slice(0, 15)}Z`);
  mkdirSync(dirname(base), { recursive: true });
  const chunk = {
    started_at: started, browser: browser.version(),
    playwright: JSON.parse(readFileSync(join(here, 'node_modules/playwright-core/package.json'), 'utf8')).version,
    web_vitals: webVitalsVersion, os: `${os.type()} ${os.release()} ${os.arch()}`, machine_location: 'Helsinki, Finland (maintainer workstation)',
    ...hostLoad(), cpu_index_ms_start: await cpuIndex(browser),
    conditions_file: relative(repoRoot, conditionsFile), conditions_sha256: sha(conditionsFile),
    collector_file: relative(repoRoot, collectorFile), collector_sha256: sha(collectorFile),
    stats_file: relative(repoRoot, statsFile), sites_sha256: sha(join(here, 'sites.json')), runner_sha256: sha(fileURLToPath(import.meta.url)),
    run_offset: offset, runs, profiles, cache_states: conditions.cache_states, steps, sites: sites.map(site => site.id),
    order: 'for run: for profile: for step: sites rotated by run index (interleaved)',
    lock: process.env.MOSO_BENCH_LOCK ?? null, load_gate_1m: Number(process.env.MOSO_BENCH_MAX_LOAD) || null,
    min_navigation_interval_ms_per_host: sitesConfig.min_navigation_interval_ms_per_host,
    mielenosoitukset_build_sha_start: await buildSha(), mielenosoitukset_home_start: await homeChallenge(),
  };
  const samples = [];
  const total = runs * profiles.length * steps.reduce((sum, step) => sum + sites.filter(site => site.steps[step]).length, 0);
  let done = 0;
  let relaunches = 0;
  try {
    for (let run = offset; run < offset + runs; run++) {
      for (const profileName of profiles) {
        const profile = conditions.profiles[profileName];
        for (const step of steps) {
          const order = sites.map((_, i) => sites[(i + run) % sites.length]);
          for (const site of order) {
            const url = site.steps[step];
            if (!url) continue;
            if (!browser.isConnected()) { relaunches++; browser = await chromium.launch(); }
            const { context, page, tracker } = await newMeasuredContext(browser, profile, step === 'detail' ? site.essential : null);
            let declined = null;
            for (const cache of conditions.cache_states) {
              const sample = { run, site: site.id, step, profile: profileName, cache, url, at: new Date().toISOString(), ...hostLoad() };
              try {
                Object.assign(sample, await measure(page, tracker, url));
                if (cache === 'cold') declined = await declineConsent(page);
                sample.consent_declined = cache === 'cold' ? declined : null;
              } catch (error) {
                sample.error = String(error?.message ?? error).split('\n')[0];
              }
              samples.push(sample);
              appendFileSync(`${base}.ndjson`, `${JSON.stringify(sample)}\n`);
            }
            await context.close().catch(() => {});
            done++;
            const last = samples.at(-2) ?? samples.at(-1);
            process.stderr.write(`[${done}/${total}] run ${run} ${profileName} ${step} ${site.id} load ${last.host_load_1m} ${last.error ? `ERROR ${last.error}` : last.blocked ? `BLOCKED ${last.blocked}` : `LCP ${Math.round(last.lcp ?? -1)} TTFB ${Math.round(last.ttfb ?? -1)}${step === 'detail' ? ` ESS ${Math.round(last.essential_ms ?? -1)}` : ''}`}\n`);
          }
        }
      }
    }
  } catch (error) {
    chunk.error = String(error?.message ?? error).split('\n')[0];
    throw error;
  } finally {
    chunk.finished_at = new Date().toISOString();
    chunk.browser_relaunches = relaunches;
    chunk.samples = samples.length;
    chunk.cpu_index_ms_end = browser.isConnected() ? await cpuIndex(browser).catch(() => null) : null;
    chunk.mielenosoitukset_build_sha_end = await buildSha();
    chunk.mielenosoitukset_home_end = await homeChallenge();
    Object.assign(chunk, Object.fromEntries(Object.entries(hostLoad()).map(([key, value]) => [`${key}_end`, value])));
    await browser.close().catch(() => {});
    appendFileSync(`${base}.chunks.ndjson`, `${JSON.stringify(chunk)}\n`);
    process.stderr.write(`Chunk done: ${samples.length} samples appended to ${base}.ndjson\n`);
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  main().catch(error => { console.error(error?.stack ?? error); process.exit(2); });
}
