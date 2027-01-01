#!/usr/bin/env node
// VELOCITY lab benchmark. Conditions: bench.config.json, which follows
// docs/performance/velocity/benchmark-protocol.md. See scripts/perf/README.md.
//
//   node scripts/perf/bench.mjs --routes fixture --target base=local:../base --target candidate=local:.
//
// Arms are counterbalanced: the target order rotates with every run and route
// (ABBA for two targets), and each sample records its position. The first
// run is a warm-up, measured but kept out of every statistic. A load that did
// not measure the requested page (non-2xx, Cloudflare challenge, interstitial
// title, another host) is invalid: it is kept out of the statistics and counted
// per arm, its URL is not loaded again, and the run exits 3. A comparison
// (later targets against the first) gives a median difference with a seeded
// bootstrap 95% interval only when both arms have the same n, at least
// min_n_for_ci.
//
// A run against the live site is refused unless it follows the VELOCITY
// production testing protocol (lib/live-guard.mjs, README "Runs against the
// live site"). Any other non-local host is refused. A run against fixture
// stacks sends nothing to the site's hosts (lib/mirror.mjs).
import { execFileSync } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { chromium } from 'playwright-core';
import { collectorScript, webVitalsVersion } from './lib/collector.mjs';
import { loadDefinitions, repoRoot, routeInstances } from './lib/definitions.mjs';
import { createLiveGuard, domainMatcher } from './lib/live-guard.mjs';
import { acquireLock, lockingAncestor } from './lib/lock.mjs';
import { createPacer, measure, newMeasuredContext } from './lib/measure.mjs';
import { launchOptions } from './lib/mirror.mjs';
import { siteContactReason } from './lib/validity.mjs';
import { describe, medianDifference } from './lib/stats.mjs';
import { defaultResultsDir, insideWorkTree, publicMeta, publicSample } from './lib/records.mjs';
import { appCommit, startStack } from './fixtures/stack.mjs';

const here = join(repoRoot, 'scripts/perf');
const require = createRequire(import.meta.url);
const config = JSON.parse(readFileSync(join(here, 'bench.config.json'), 'utf8'));

const { values: args } = parseArgs({ options: {
  target: { type: 'string', multiple: true, default: [] },
  // Runs the hosts of local: targets as this user (sudo), apart from the harness.
  'target-user': { type: 'string' },
  routes: { type: 'string', default: 'production' },
  only: { type: 'string' },
  profiles: { type: 'string', default: Object.keys(config.profiles).join(',') },
  cache: { type: 'string', default: config.cache_states.join(',') },
  runs: { type: 'string', default: String(config.runs) },
  'warmup-runs': { type: 'string', default: String(config.warmup_runs) },
  label: { type: 'string', default: 'bench' },
  'out-dir': { type: 'string', default: defaultResultsDir() },
  summarize: { type: 'string' },
  headed: { type: 'boolean', default: false },
  lock: { type: 'string' },
  'wait-for-quiet': { type: 'string' },
  'quiet-timeout-min': { type: 'string', default: '30' },
  lane: { type: 'string' },
  'prod-gate': { type: 'string', default: process.env.VELOCITY_PROD_GATE },
  'owner-session': { type: 'string', default: process.env.VELOCITY_OWNER_SESSION },
  'planned-minutes': { type: 'string' },
  'also-live-domains': { type: 'string' },
  prod: { type: 'boolean', default: false },
} });

// The site's own domains are always guarded; --also-live-domains can only add
// to them (to test the guard against a local server, which then also counts
// as first-party in the samples), never remove one.
const extraLiveDomains = (args['also-live-domains'] ?? '').split(',').map(domain => domain.trim()).filter(Boolean);
const liveDomains = [...config.live_site.domains, ...extraLiveDomains];
const firstPartyDomains = [...config.first_party_domains, ...extraLiveDomains];
const isLive = domainMatcher(liveDomains);
const isLoopback = value => {
  try {
    const host = new URL(value).hostname.replace(/^\[|\]$/g, '');
    return host === 'localhost' || host === '::1' || /^127(\.\d{1,3}){3}$/.test(host);
  } catch { return false; }
};
// The lane names the queue ticket and the user agent marker; a live run must give it.
const lane = args.lane ?? 'bench';

const NUMERIC = ['ttfb', 'ttfb_waiting', 'redirect_ms', 'fcp', 'lcp', 'lcp_ttfb', 'lcp_resource_load_delay',
  'lcp_resource_load_duration', 'lcp_element_render_delay', 'cls', 'tbt', 'long_task_count', 'long_task_total_ms',
  'long_task_max_ms', 'transfer_kib', 'transfer_document_kib', 'transfer_script_kib', 'transfer_stylesheet_kib',
  'transfer_font_kib', 'transfer_image_kib', 'transfer_fetch_kib', 'transfer_other_kib', 'request_count',
  'third_party_requests_before_lcp', 'render_blocking_count'];
const COMPARED = ['ttfb', 'fcp', 'lcp', 'cls', 'tbt', 'transfer_kib', 'request_count'];
const helsinki = iso => new Date(iso).toLocaleString('sv-SE', { timeZone: 'Europe/Helsinki' }) + ' Europe/Helsinki';
const firstLine = error => String(error?.message ?? error).split('\n')[0];

function wholeNumber(name, value, min) {
  const number = Number(value);
  if (!Number.isInteger(number) || number < min) throw new Error(`--${name} must be a whole number of at least ${min}, got "${value}"`);
  return number;
}

function cacheStates(list) {
  const states = list.split(',').map(state => state.trim()).filter(Boolean);
  for (const state of states) if (!['cold', 'warm'].includes(state)) throw new Error(`Unknown cache state "${state}"`);
  if (states.includes('warm') && !states.includes('cold')) throw new Error('A warm load reuses the cold load\'s context, so --cache warm needs cold too');
  return ['cold', 'warm'].filter(state => states.includes(state));
}

function instancesFor(set) {
  const { routes } = loadDefinitions();
  const configured = config.route_sets[set];
  if (!configured) throw new Error(`Unknown route set ${set}`);
  const map = typeof configured === 'string'
    ? JSON.parse(readFileSync(join(here, configured.split('#')[0]), 'utf8'))[configured.split('#')[1]]
    : Object.fromEntries(Object.entries(configured).filter(([key]) => key.startsWith('/')));
  let instances = routeInstances(routes, map);
  if (args.only) {
    const keep = args.only.split(',');
    instances = instances.filter(instance => keep.includes(instance.route.route) || keep.includes(instance.path));
    if (!instances.length) throw new Error(`--only "${args.only}" matches no route or path in route set ${set}`);
  }
  return instances;
}

async function startTarget(spec) {
  const [name, ...rest] = spec.split('=');
  const value = rest.join('=');
  if (!name || !value) throw new Error(`Bad --target ${spec}`);
  if (value.startsWith('local:')) {
    const appRoot = resolve(value.slice('local:'.length));
    const targetUser = args['target-user'] ?? null;
    const stack = await startStack({ appRoot, repoRoot, targetUser });
    return { name, kind: 'local-fixture-stack', baseUrl: stack.compressedUrl, commit: appCommit(appRoot, { unpacked: targetUser !== null }), host_pid: stack.pid,
      mirrorLog: stack.mirrorLog, refusedConnections: stack.refusedConnections, stop: stack.stop };
  }
  const baseUrl = value.replace(/\/+$/, '');
  // A live target's /health is read only after the guard has started (it counts against the budget).
  if (isLive(baseUrl)) return { name, kind: 'url', live: true, baseUrl, commit: null, stop: async () => {} };
  let commit = null;
  try { commit = (await (await fetch(`${baseUrl}/health`, { headers: { 'User-Agent': `moso-velocity-lab/${lane}` } })).json()).build_sha ?? null; } catch { /* no health endpoint */ }
  return { name, kind: 'url', baseUrl, commit, stop: async () => {} };
}

/** Arm order for one run and route: rotate by run + route index (ABBA for two arms). */
function rotation(targets, offset) {
  const shift = offset % targets.length;
  return [...targets.slice(shift), ...targets.slice(0, shift)];
}

/** Optional gate: wait until the host's 1-minute load is at most max before a chunk. */
async function waitForQuiet(max, timeoutMs) {
  const started = Date.now();
  while (os.loadavg()[0] > max) {
    if (Date.now() - started >= timeoutMs) return { waited_ms: Date.now() - started, busy: true };
    await new Promise(done => setTimeout(done, 15000));
  }
  return { waited_ms: Date.now() - started, busy: false };
}

async function cpuIndex(browser) {
  // Fixed CPU work, unthrottled, so runs on different machines can be told apart.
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

const usable = sample => !sample.error && !sample.invalid && !sample.warmup;

function summarize(meta, samples) {
  const minN = meta.min_n_for_ci ?? config.min_n_for_ci;
  const groups = new Map();
  for (const sample of samples) {
    const key = [sample.target, sample.profile, sample.cache, sample.path].join('|');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(sample);
  }
  const rows = [];
  for (const [key, list] of groups) {
    const [target, profile, cache, path] = key.split('|');
    const valid = list.filter(usable);
    rows.push({ target, profile, cache, path, route: list[0].route, label: list[0].label,
      n: valid.length, errors: list.filter(sample => sample.error).length,
      invalid: list.filter(sample => sample.invalid).length, warmup: list.filter(sample => sample.warmup && !sample.error && !sample.invalid).length,
      stats: Object.fromEntries(NUMERIC.map(metric => [metric, describe(valid.map(sample => sample[metric]))])) });
  }
  const arms = {};
  for (const sample of samples) {
    const arm = arms[sample.target] ??= { valid: 0, errors: 0, invalid: 0, warmup: 0 };
    if (sample.error) arm.errors++;
    else if (sample.invalid) arm.invalid++;
    else if (sample.warmup) arm.warmup++;
    else arm.valid++;
  }
  const comparisons = [];
  const [first, ...others] = meta.targets.map(target => target.name);
  for (const other of others) {
    for (const row of rows.filter(entry => entry.target === first)) {
      const pick = name => samples.filter(sample => usable(sample) && sample.target === name && sample.profile === row.profile
        && sample.cache === row.cache && sample.path === row.path);
      const a = pick(first);
      const b = pick(other);
      // Failed or invalid samples are rarely random: an arm that loses its slow
      // loads would look faster. Unequal n is reported, not compared.
      const reason = a.length !== b.length ? `unequal n (${a.length} vs ${b.length})`
        : a.length < minN ? `n ${a.length} is below ${minN}` : null;
      comparisons.push({ baseline: first, candidate: other, profile: row.profile, cache: row.cache, path: row.path,
        n: [a.length, b.length], reason,
        metrics: reason ? null : Object.fromEntries(COMPARED.map(metric => [metric,
          medianDifference(a.map(s => s[metric]), b.map(s => s[metric]), { ...config.bootstrap, minN })])) });
    }
  }
  return {
    rows, arms, comparisons,
    errors: samples.filter(sample => sample.error).length,
    invalid: samples.filter(sample => sample.invalid).length,
    // Absent from a public copy, whose samples carry no load.
    ...(samples.some(sample => Number.isFinite(sample.host_load1)) ? { host_load1: describe(samples.map(sample => sample.host_load1)) } : {}),
    lock_wait_ms: describe(samples.map(sample => sample.lock_wait_ms)),
    site_blocked: [...new Set(samples.flatMap(sample => sample.site_blocked ?? []))],
  };
}

function markdown(meta, summary) {
  const { routes } = loadDefinitions();
  const budget = Object.fromEntries(routes.map(route => [route.route, route]));
  const f = (value, digits = 0) => value == null ? '–' : Number(value).toFixed(digits);
  const lines = [`# VELOCITY lab benchmark: ${meta.label}`, '',
    `- Started ${helsinki(meta.started_at)}, finished ${helsinki(meta.finished_at)}${meta.interrupted ? ' (interrupted)' : ''}`,
    `- Browser ${meta.browser}, Playwright ${meta.playwright}, web-vitals ${meta.web_vitals}, ${meta.os}${meta.cpu_count ? `, ${meta.cpu_count} CPUs` : ''}, CPU index ${meta.cpu_index_ms} ms (lower is faster)`,
    `- Location: ${meta.location}`,
    `- Harness commit ${meta.harness_commit?.slice(0, 12) ?? 'unknown'}${meta.harness_dirty ? ' with uncommitted changes' : ''}, conditions \`scripts/perf/bench.config.json\` (${meta.config_sha})`,
    `- Targets: ${meta.targets.map(target => `${target.name} = ${target.kind === 'url' ? target.baseUrl : 'local fixture stack'} (commit ${target.commit?.slice(0, 12) ?? 'unknown'})`).join('; ')}`,
    `- Runs per cell ${meta.runs} after ${meta.warmup_runs ?? 0} warm-up run(s) left out; profiles ${meta.profiles.join(', ')}; cache ${meta.cache_states.join(', ')}; arm order ${meta.arm_order ?? 'fixed'}`,
    `- Samples per arm: ${Object.entries(summary.arms).map(([name, arm]) => `${name} ${arm.valid} valid, ${arm.errors} failed, ${arm.invalid} invalid, ${arm.warmup} warm-up`).join('; ')}`,
    `- Host load (1-minute average) at each sample: ${summary.host_load1?.n ? `p50 ${summary.host_load1.p50}, max ${summary.host_load1.max}` : 'not in this copy'}; quiet gate ${meta.wait_for_quiet ?? 'off'}; lock ${meta.lock ? `per route chunk through the lab queue, wait p50 ${f(summary.lock_wait_ms?.p50)} ms, max ${f(summary.lock_wait_ms?.max)} ms` : 'off'}`,
    ...Object.entries(meta.refused_urls ?? {}).map(([url, entry]) => `- Not measured: ${url}: ${entry.reason}; ${entry.skipped} later loads skipped`),
    ...Object.entries(meta.aborted_targets ?? {}).map(([name, reason]) => `- Target ${name} stopped: ${reason}`),
    ...(meta.lock_overrun ? [`- **Stopped early: ${meta.lock_overrun}.**`] : []),
    ...(meta.contaminated ? [`- **Invalid run: ${meta.contaminated}.** Under the production testing protocol, a run in which the site answered with cf-mitigated, 403 or 5xx is re-run, and none of its numbers count.`] : []),
    ...(meta.live_site ? [`- Live-site guard (run ${meta.live_site.run_id}): request budget ${meta.live_site.budget_rpm} per minute to the site's hosts, ${meta.live_site.requests_counted} requests counted, at most ${meta.live_site.max_requests_in_a_minute} in one minute${meta.live_site.cap_exceeded ? ' (**over the budget**: one load needed more than reserved)' : ''}; user agent marker \`${meta.live_site.ua_marker}\`; ${meta.live_site.stop_reason ? `stopped: ${meta.live_site.stop_reason}` : 'no stop condition met'}`] : []),
    ...(meta.host_contact ? [`- **Invalid run: a fixture host tried ${meta.host_contact} time(s) to connect to an address that is not loopback** (${meta.targets.filter(target => target.refused_connections?.length).map(target => `${target.name}: ${[...new Set(target.refused_connections.map(({ host, port }) => `${host}:${port}`))].join(', ')}`).join('; ')}). The connections were refused; none of the run's numbers count.`] : []),
    ...(meta.site_contact ? [`- **Invalid run: ${meta.site_contact} load(s) reached for the live site**, which a run that is not on the live site must never do. None of its numbers count; find where the page or the stack reaches the site's hosts.`] : []),
    ...(meta.site_hosts_blocked && !meta.site_mirror && !meta.site_contact && !meta.host_contact ? ['- The live site was not contacted: the browser could not resolve its hosts, and no load reached for them.'] : []),
    ...(meta.site_mirror && !meta.site_contact && !meta.host_contact ? [`- The live site was not contacted. ${meta.targets.filter(target => target.site_mirror).map(target => `${target.name}: the local mirror served ${target.site_mirror.served} cdn2 vendor files from hash-checked copies${Object.keys(target.site_mirror.missing).length ? ` and answered 404 for ${Object.entries(target.site_mirror.missing).map(([url, count]) => `\`${url}\` (${count})`).join(', ')}` : ''}`).join('; ')}. ${summary.site_blocked?.length ? `The browser failed these requests to the site: ${summary.site_blocked.map(url => `\`${url}\``).join(', ')}.` : 'The browser\'s safety net caught no request to the site.'}`] : []),
    ...(meta.warnings ?? []).map(warning => `- Warning: ${warning}`),
    `- ${config.throttling_note}`,
    '- Lab results never prove field targets. Budget marks compare lab p95 with the route budget for orientation only. INP is not measured (no interaction); TBT is the lab proxy.', ''];
  for (const profile of meta.profiles) {
    for (const cache of meta.cache_states) {
      lines.push(`## ${profile}, ${cache} cache`, '',
        '| Target | Route | Instance | n (failed/invalid) | TTFB p50/p95 | FCP p50/p95 | LCP p50/p75/p95/max | CLS p75/p95 | TBT p50/p95 | KiB p50 | Req p50 | 3p<LCP p50 |',
        '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |');
      for (const row of summary.rows.filter(entry => entry.profile === profile && entry.cache === cache)) {
        const s = row.stats;
        const mark = (metric, stat, limit) => s[metric].n && limit != null && s[metric][stat] > limit ? ' ✗' : '';
        const b = budget[row.route] ?? {};
        lines.push(`| ${row.target} | \`${row.route}\` | ${row.label} | ${row.n ?? s.lcp.n ?? 0} (${row.errors ?? 0}/${row.invalid ?? 0}) | ${f(s.ttfb.p50)}/${f(s.ttfb.p95)}${mark('ttfb', 'p95', b.TTFB)} | ${f(s.fcp.p50)}/${f(s.fcp.p95)} | ${f(s.lcp.p50)}/${f(s.lcp.p75)}/${f(s.lcp.p95)}/${f(s.lcp.max)}${mark('lcp', 'p95', b.LCP)} | ${f(s.cls.p75, 3)}/${f(s.cls.p95, 3)}${mark('cls', 'p95', b.CLS)} | ${f(s.tbt.p50)}/${f(s.tbt.p95)} | ${f(s.transfer_kib.p50, 1)} | ${f(s.request_count.p50)} | ${f(s.third_party_requests_before_lcp.p50)} |`);
      }
      lines.push('');
    }
  }
  if (summary.comparisons.length) {
    lines.push('## Comparisons (candidate minus baseline, median, bootstrap 95% CI)', '',
      'Intervals resample each arm independently (run pairing is not used) and are not corrected for the number of comparisons.', '',
      '| Baseline → candidate | Profile | Cache | Path | n | TTFB | LCP | CLS | TBT | KiB | Note |',
      '| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |');
    const d = (value, digits = 0) => value ? `${value.difference.toFixed(digits)} [${value.ci95[0].toFixed(digits)}, ${value.ci95[1].toFixed(digits)}]` : '–';
    for (const c of summary.comparisons) {
      const m = c.metrics ?? {};
      lines.push(`| ${c.baseline} → ${c.candidate} | ${c.profile} | ${c.cache} | \`${c.path}\` | ${c.n?.join('/') ?? '–'} | ${d(m.ttfb)} | ${d(m.lcp)} | ${d(m.cls, 3)} | ${d(m.tbt)} | ${d(m.transfer_kib, 1)} | ${c.reason ?? ''} |`);
    }
  }
  return `${lines.join('\n')}\n`;
}

/**
 * Writes the result files. Inside a git work tree they are a copy meant to be
 * committed, so they carry no host detail (lib/records.mjs), the sample
 * stream included.
 */
function write(meta, samples, base) {
  if (insideWorkTree(dirname(base))) {
    meta = publicMeta(meta);
    samples = samples.map(publicSample);
    writeFileSync(`${base}.ndjson`, samples.map(sample => `${JSON.stringify(sample)}\n`).join(''));
  }
  const summary = summarize(meta, samples);
  writeFileSync(`${base}.json`, `${JSON.stringify({ schema: 'moso-perf-bench/2', meta, summary, samples }, null, 1)}\n`);
  writeFileSync(`${base}.md`, markdown(meta, summary));
  return summary;
}

function uniqueBase(dir, iso, label) {
  const stamp = iso.slice(0, 19).replace(/[-:]/g, '').replace('T', '-');
  let base = join(dir, `${stamp}-${label}`);
  for (let suffix = 2; existsSync(`${base}.json`); suffix++) base = join(dir, `${stamp}-${label}-${suffix}`);
  return base;
}

function git(...gitArgs) {
  try { return execFileSync('git', ['-C', repoRoot, ...gitArgs], { encoding: 'utf8' }).trim(); } catch { return null; }
}

async function main() {
  if (args.summarize) {
    const file = JSON.parse(readFileSync(args.summarize, 'utf8'));
    const lines = readFileSync(args.summarize.replace(/\.json$/, '.ndjson'), 'utf8').trim().split('\n').filter(Boolean);
    const summary = write(file.meta, lines.map(line => JSON.parse(line)), args.summarize.replace(/\.json$/, ''));
    if (summary.invalid || summary.errors) process.exitCode = 3;
    return;
  }
  const runs = wholeNumber('runs', args.runs, 1);
  const warmupRuns = wholeNumber('warmup-runs', args['warmup-runs'], 0);
  const profiles = args.profiles.split(',');
  for (const profile of profiles) if (!config.profiles[profile]) throw new Error(`Unknown profile ${profile}`);
  const caches = cacheStates(args.cache);
  const instances = instancesFor(args.routes);
  if (!args.target.length) throw new Error('Give at least one --target name=URL or name=local:<checkout>');
  const quiet = args['wait-for-quiet'] == null ? null : Number(args['wait-for-quiet']);
  if (quiet != null && !(quiet >= 0)) throw new Error(`--wait-for-quiet must be the host's 1-minute load at most, got "${args['wait-for-quiet']}"`);
  const quietTimeoutMs = wholeNumber('quiet-timeout-min', args['quiet-timeout-min'], 0) * 60000;
  const navigations = (runs + warmupRuns) * profiles.length * instances.length * args.target.length * caches.length;
  if (navigations > config.max_navigations) {
    throw new Error(`${navigations} page loads planned; the cap is ${config.max_navigations} (bench.config.json max_navigations)`);
  }
  if (args.lock) {
    // Inside lockf or flock on the same file (any ancestor, any spelling of
    // the path), the per-chunk lock would wait for its own parent forever.
    const holder = lockingAncestor(args.lock);
    if (holder) {
      throw new Error(`This run is already inside "${holder.slice(0, 80)}"; with --lock the harness takes ${args.lock} per chunk itself, so drop the wrapper`);
    }
  }
  const specs = args.target.map(spec => ({ spec, value: spec.split('=').slice(1).join('=') }));
  const liveSpecs = specs.filter(({ value }) => !value.startsWith('local:') && isLive(value));
  const localSpecs = specs.filter(({ value }) => value.startsWith('local:'));
  // Only loopback hosts, fixture stacks and (under the protocol) the live site.
  // The harness counts requests only to the site's hosts, so it has no budget
  // for any other host.
  const otherSpecs = specs.filter(({ value }) => !value.startsWith('local:') && !isLive(value) && !isLoopback(value));
  if (otherSpecs.length) {
    throw new Error(`${otherSpecs.map(({ spec }) => spec).join(', ')}: only loopback addresses, local: fixture stacks and the live site (with --prod) can be targets`);
  }
  // A local target's loads must never reach the site, so the browser cannot
  // resolve the site's hosts in a local run; a live run needs them. The two
  // never share a run.
  const notLive = specs.filter(({ value }) => value.startsWith('local:') || !isLive(value));
  if (liveSpecs.length && notLive.length) {
    throw new Error(`${notLive.map(({ spec }) => spec).join(', ')}: a loopback or fixture target cannot share a run with the live site; run them separately`);
  }
  if (args.prod && !liveSpecs.length) throw new Error('--prod is for runs against the live site, and no target is on it');
  let guard = null;
  if (liveSpecs.length) {
    if (!args.prod) {
      throw new Error(`${liveSpecs.map(({ spec }) => spec).join(', ')} is the live site: add --prod to confirm a production run under the VELOCITY production testing protocol`);
    }
    for (const [option, hint] of [['lane', 'your lane, for the user agent marker and the ledger'], ['prod-gate', 'the gate file (or VELOCITY_PROD_GATE)'], ['owner-session', 'your session id (or VELOCITY_OWNER_SESSION)'],
      ['planned-minutes', 'when the run must end at the latest'], ['lock', 'the shared timing lock']]) {
      if (!args[option]) throw new Error(`A run against the live site needs --${option}: ${hint}. See the VELOCITY production testing protocol.`);
    }
    const hosts = [...new Set(liveSpecs.map(({ value }) => new URL(value).host))];
    guard = createLiveGuard({ gateFile: resolve(args['prod-gate']), lane: args.lane, ownerSession: args['owner-session'],
      plannedMinutes: wholeNumber('planned-minutes', args['planned-minutes'], 1), targetHost: hosts.join(','),
      paths: instances.map(instance => instance.path), domains: liveDomains, stopTtfbMs: config.live_site.stop_ttfb_ms });
  }
  // Runs that are not on the live site (fixture stacks, loopback targets): a fixture
  // stack mirrors cdn2; the browser cannot resolve the site's hosts and fails any
  // request to them that is left, and such a request voids the run.
  const siteBlock = liveSpecs.length ? null : config.live_site.domains;
  const browserOptions = launchOptions({ headed: args.headed, siteBlock });
  const launch = () => chromium.launch(browserOptions);
  const warnings = [];
  if (runs < config.min_n_for_ci) {
    warnings.push(`--runs ${runs} is below ${config.min_n_for_ci} (benchmark-protocol.md): percentiles are rough and no confidence interval is computed`);
  }
  for (const warning of warnings) process.stderr.write(`warning: ${warning}\n`);

  const targets = [];
  const samples = [];
  let browser = null;
  let lock = null;
  let meta = null;
  let base = null;
  let stopping = false;
  let fatal = null;
  let session = null;
  if (guard) guard.onStop = reason => {
    process.stderr.write(`live-site stop: ${reason}\n`);
    session?.page.close().catch(() => {});
  };
  let overrun = null;
  // A chunk that holds the lab lock too long ends the run through the normal
  // stop, so the ledger end record and the results are still written.
  const onOverrun = minutes => {
    overrun = `a chunk held the lab lock past ${minutes} min`;
    process.stderr.write(`${overrun}: stopping the run, then writing results\n`);
    stopping = true;
    if (guard) guard.stop('lock', overrun);
    else session?.page.close().catch(() => {});
    // Last resort if the stop itself hangs: ending the process releases the
    // lock, and the exit hook below still writes the ledger end record.
    setTimeout(() => process.exit(4), 120000).unref();
  };
  const onSignal = signal => {
    if (stopping) {
      guard?.endNow('paused:operator quit');
      process.exit(130);
    }
    stopping = true;
    process.stderr.write(`${signal}: finishing the current load, then writing results (again to quit at once)\n`);
  };
  process.on('SIGINT', onSignal);
  process.on('SIGTERM', onSignal);
  process.on('SIGHUP', onSignal);
  // Whatever way the process ends, a live run's ledger gets its end record.
  const onExit = () => guard?.endNow('paused:the harness exited before its end record');
  process.on('exit', onExit);
  try {
    for (const spec of args.target) targets.push(await startTarget(spec));
    browser = await launch();
    const started = new Date().toISOString();
    mkdirSync(args['out-dir'], { recursive: true });
    base = uniqueBase(args['out-dir'], started, args.label);
    const record = insideWorkTree(args['out-dir']) ? publicSample : sample => sample;
    meta = {
      label: args.label, started_at: started, finished_at: null, interrupted: false,
      browser: `Chromium ${browser.version()}`, playwright: require('playwright-core/package.json').version,
      web_vitals: webVitalsVersion,
      os: `${os.type()} ${os.release()} ${os.arch()}`, cpu_count: os.cpus().length, cpu_index_ms: await cpuIndex(browser),
      location: process.env.PERF_LOCATION ?? 'not stated',
      harness_commit: git('rev-parse', 'HEAD'), harness_dirty: Boolean(git('status', '--porcelain', '--', 'scripts/perf')),
      config_sha: git('hash-object', join(here, 'bench.config.json'))?.slice(0, 12) ?? null,
      targets: targets.map(({ stop, mirrorLog, refusedConnections, ...target }) => target),
      route_set: args.routes, partial: Boolean(args.only), runs, warmup_runs: warmupRuns, profiles, cache_states: caches,
      arm_order: targets.length > 1 ? 'rotated per run and route (ABBA for two arms); position recorded per sample' : 'single arm',
      min_n_for_ci: config.min_n_for_ci, wait_for_quiet: quiet, lock: args.lock ?? null,
      refused_urls: {}, aborted_targets: {}, browser_relaunches: 0, warnings,
      live_site: null, contaminated: null, site_mirror: localSpecs.length > 0, site_hosts_blocked: Boolean(siteBlock),
      browser_args: browserOptions.args,
      instances: instances.map(instance => ({ route: instance.route.route, path: instance.path, label: instance.label })),
    };
    writeFileSync(`${base}.json`, `${JSON.stringify({ schema: 'moso-perf-bench/2', meta: insideWorkTree(args['out-dir']) ? publicMeta(meta) : meta, samples: [] })}\n`);
    writeFileSync(`${base}.ndjson`, '');
    const pace = createPacer(config.min_navigation_interval_ms);
    const collector = collectorScript();
    const uaMarker = guard?.uaMarker ?? `moso-velocity-lab/${lane}`;
    if (guard) await guard.start();
    // The live site's build, read once inside the first chunk (under the lock, after the cool-off) and counted.
    const readHealth = async () => {
      for (const target of targets.filter(entry => entry.live)) {
        if (await guard.waitForBudget(1)) return;
        const url = `${target.baseUrl}/health`;
        guard.onRequest(`health ${target.name}`, url);
        try {
          const response = await fetch(url, { headers: { 'User-Agent': uaMarker }, signal: AbortSignal.timeout(15000) });
          guard.onResponse(url, response.status, Object.fromEntries(response.headers));
          if (response.ok) target.commit = (await response.json()).build_sha ?? null;
        } catch { /* no health endpoint */ }
      }
    };
    // Requests to the site's hosts that one load needed before, per URL, profile and cache state.
    const reservations = new Map();
    let firstChunk = true;
    const consecutiveInvalid = new Map();
    const total = (runs + warmupRuns) * profiles.length * instances.length * targets.length;
    let done = 0;
    outer: for (let run = 0; run < runs + warmupRuns; run++) {
      for (const profileName of profiles) {
        const profile = config.profiles[profileName];
        for (const [index, instance] of instances.entries()) {
          if (stopping || guard?.stopReason) break outer;
          // One chunk = every arm for one run, profile and route: under a minute.
          // Each chunk queues anew, so a job that queued meanwhile goes first.
          const gate = quiet == null ? null : await waitForQuiet(quiet, quietTimeoutMs);
          lock = args.lock ? await acquireLock(args.lock, { lane, onOverrun }) : null;
          try {
            if (guard) {
              // Another lane may have used the budget just before this chunk took the
              // lock (another job was ahead in the queue): hold the lock for one
              // budget window first, so that lane's requests age out.
              if (firstChunk || lock.contended) {
                const until = Date.now() + config.live_site.cool_off_ms;
                while (Date.now() < until && !guard.check() && !stopping) await new Promise(done => setTimeout(done, Math.min(5000, until - Date.now())));
              }
              if (guard.check() || await guard.checkAddress()) continue;
              if (firstChunk) await readHealth();
              firstChunk = false;
              if (guard.stopReason) continue;
            }
            for (const [position, target] of rotation(targets, run + index).entries()) {
              done++;
              if (guard?.stopReason || stopping) break;
              const url = `${target.baseUrl}${instance.path}`;
              if (target.aborted) continue;
              if (meta.refused_urls[url]) { meta.refused_urls[url].skipped += caches.length; continue; }
              if (!browser.isConnected()) {
                meta.browser_relaunches++;
                browser = await launch();
              }
              session = null;
              let setupError = null;
              try {
                session = await newMeasuredContext(browser, profile, { blockedUrls: config.blocked_urls, collector, uaMarker,
                  observer: target.live ? guard : null, siteBlock: target.live ? null : siteBlock });
              } catch (error) {
                setupError = `context setup: ${firstLine(error)}`;
              }
              for (const cache of caches) {
                if (guard?.stopReason || stopping) break;
                if (meta.refused_urls[url]) { meta.refused_urls[url].skipped++; continue; }
                const reservationKey = `${target.name} ${profileName} ${cache} ${url}`;
                const loadPace = !target.live ? pace : async () => {
                  // A page seen before reserves the most it needed; an unseen page twice the most any
                  // page needed so far; the very first load waits for an empty window.
                  const most = Math.max(0, ...reservations.values());
                  const reserve = (reservations.get(reservationKey) ?? (most ? 2 * most : guard.budget.cap)) + config.live_site.reserve_margin;
                  const reason = await guard.waitForBudget(reserve);
                  if (reason) throw new Error(`live-site stop before the load: ${reason}`);
                  await pace();
                };
                const sample = { run, ...(run < warmupRuns ? { warmup: true } : {}), position, target: target.name,
                  profile: profileName, cache, route: instance.route.route, path: instance.path, label: instance.label,
                  // host_load1 is read again as the navigation starts (measure()).
                  at: new Date().toISOString(), host_load1: Math.round(os.loadavg()[0] * 100) / 100,
                  ...(session?.throttle ? { throttle_set: session.throttle } : {}),
                  ...(gate ? { host_waited_ms: gate.waited_ms } : {}), ...(lock ? { lock_wait_ms: lock.waited_ms } : {}) };
                const refusedBefore = target.refusedConnections?.().length ?? 0;
                try {
                  if (setupError) throw new Error(setupError);
                  if (gate?.busy) throw new Error(`host busy: load above ${quiet} for ${args['quiet-timeout-min']} min; not loaded`);
                  Object.assign(sample, await measure(session.page, session.tracker, url,
                    { observation: config.observation, pace: loadPace, firstPartyDomains, blockedUrls: config.blocked_urls }));
                } catch (error) {
                  sample.error = guard?.stopReason ? `live-site stop: ${guard.stopReason}` : firstLine(error);
                }
                const refused = target.refusedConnections?.().slice(refusedBefore) ?? [];
                const contact = refused.length
                  ? `the fixture host tried to connect to ${[...new Set(refused.map(({ host, port }) => `${host}:${port}`))].join(', ')}, and only loopback addresses are allowed`
                  : !target.live && !sample.error ? siteContactReason(sample) : null;
                if (contact) {
                  sample.invalid = contact;
                  meta.site_contact = (meta.site_contact ?? 0) + 1;
                  target.aborted = `stopped at the first load that ${contact}`;
                  meta.aborted_targets[target.name] = target.aborted;
                }
                if (target.live) {
                  if (!sample.error) guard.afterLoad(sample);
                  if (sample.site_requests != null) {
                    reservations.set(reservationKey, Math.max(reservations.get(reservationKey) ?? 0, sample.site_requests));
                  }
                  if (guard.stopReason) {
                    target.aborted = `live-site stop: ${guard.stopReason}`;
                    meta.aborted_targets[target.name] = target.aborted;
                  }
                }
                if (sample.invalid) {
                  meta.refused_urls[url] = { reason: sample.invalid, skipped: 0 };
                  const count = (consecutiveInvalid.get(target.name) ?? 0) + 1;
                  consecutiveInvalid.set(target.name, count);
                  // A live site that errors or challenges is not loaded again in this run.
                  if (target.kind === 'url' && (sample.status >= 500 || sample.cf_mitigated)) {
                    target.aborted = `stopped at the first server error or challenge: ${sample.invalid}`;
                    meta.aborted_targets[target.name] = target.aborted;
                  } else if (count >= config.max_consecutive_invalid) {
                    target.aborted = `${count} invalid loads in a row, the last: ${sample.invalid}`;
                    meta.aborted_targets[target.name] = target.aborted;
                  }
                } else if (!sample.error) {
                  consecutiveInvalid.set(target.name, 0);
                }
                samples.push(sample);
                appendFileSync(`${base}.ndjson`, `${JSON.stringify(record(sample))}\n`);
              }
              // The page closes first, while its analytics stub is still in place.
              await session?.page.close().catch(() => {});
              await session?.context.close().catch(() => {});
              session = null;
              const last = samples.at(-1);
              if (!last) continue;
              const outcome = last.error ? `FAILED ${last.error}` : last.invalid ? `INVALID ${last.invalid}`
                : `LCP ${Math.round(last.lcp ?? -1)} TTFB ${Math.round(last.ttfb ?? -1)}`;
              process.stderr.write(`[${done}/${total}] run ${run}${last.warmup ? ' (warm-up)' : ''} ${profileName} ${target.name} ${instance.path} load ${last.host_load1} ${outcome}\n`);
            }
          } finally {
            await lock?.release();
            lock = null;
          }
        }
      }
    }
  } catch (error) {
    fatal = error;
    throw error;
  } finally {
    process.off('SIGINT', onSignal);
    process.off('SIGTERM', onSignal);
    process.off('SIGHUP', onSignal);
    await lock?.release().catch(() => {});
    // Pages close before the browser, so nothing they send on the way out
    // escapes the stub and the blocked URLs.
    await session?.page.close().catch(() => {});
    await session?.context.close().catch(() => {});
    await browser?.close().catch(() => {});
    for (const target of targets) {
      const entry = meta?.targets.find(item => item.name === target.name);
      if (entry && target.mirrorLog) entry.site_mirror = target.mirrorLog();
      const refused = target.refusedConnections?.() ?? [];
      if (entry && target.refusedConnections) entry.refused_connections = refused;
      if (refused.length && meta) meta.host_contact = (meta.host_contact ?? 0) + refused.length;
      await target.stop().catch(() => {});
    }
    if (guard) {
      const result = guard.stopReason ? `paused:${guard.stopReason}` : fatal ? `paused:error: ${firstLine(fatal)}`
        : stopping ? 'paused:operator stop' : 'ok';
      try { await guard.end(result); } catch (error) { process.stderr.write(`Could not write the ledger end record: ${firstLine(error)}\n`); }
      if (guard.stopReason) process.stderr.write(`Live-site run stopped: ${guard.stopReason}. Tell the VELOCITY lead.\n`);
    }
    if (meta) {
      meta.finished_at = new Date().toISOString();
      meta.interrupted = stopping;
      if (overrun) meta.lock_overrun = overrun;
      if (guard) {
        meta.live_site = guard.summary();
        if (guard.stopKind === 'response') meta.contaminated = `the site answered ${guard.stopReason}`;
      }
      const summary = write(meta, samples, base);
      process.stderr.write(`Wrote ${base}.json, .md and .ndjson (${samples.length} samples: ${summary.errors} failed, ${summary.invalid} invalid)\n`);
      if (summary.invalid || summary.errors || guard?.stopReason || overrun || meta.host_contact) process.exitCode = 3;
    }
  }
}

main().catch(error => { console.error(error?.stack ?? error); process.exitCode = 2; });
