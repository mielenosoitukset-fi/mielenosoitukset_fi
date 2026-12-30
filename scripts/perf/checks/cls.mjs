// VELOCITY layout-stability check (lane velocity-cls).
//
// Loads every route instance in a fresh Chromium context at 390x844 and
// 1440x900 and reports cumulative layout shift (`cls_mobile`, `cls_desktop`) (web-vitals session windows,
// shifts within 500 ms of input excluded) against the route's CLS budget.
// Listing routes also submit a search, answered after the 500 ms input grace
// period, and report that as `cls_filter_<profile>`.
//
// Deterministic by construction rather than by luck: there is no CPU or network
// throttling. Instead every class of late content arrives after a fixed delay,
// so the first paint always happens before it, as on a slow phone:
//   - fixture API answers (ctx.apiUrl) after API_DELAY_MS,
//   - images after IMAGE_DELAY_MS (the fixture's with-image event has a
//     landscape gallery picture, the worst case for the gallery's 4:5 box),
//   - the cdn2 Bootstrap stylesheet from the repository's vendor copy,
//   - Google Fonts and every other third-party request are aborted.
// So font-swap shifts are NOT covered here (they depend on web fonts the check
// blocks); the critical-path lane owns those. Attribution and field-like
// throttled traces: scripts/perf/cls_trace.py.
import { chromium } from 'playwright-core';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

export const needsBrowser = true;

const RUNS = 3;
const API_DELAY_MS = 700;
const FILTER_API_DELAY_MS = 900;
const IMAGE_DELAY_MS = 1200;
const SETTLE_MS = 1500;
const PROFILES = {
  mobile: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true },
  desktop: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, isMobile: false, hasTouch: false },
};
const BOOTSTRAP = 'https://cdn2.mielenosoitukset.fi/vendor/bootstrap/5.3.0/bootstrap.min.css';

const OBSERVER = `
  window.__shifts = [];
  window.__phase = 'load';
  const describe = (node) => {
    let el = node && (node.nodeType === 1 ? node : node.parentElement);
    if (!el) return null;
    const parts = [];
    for (let e = el, i = 0; e && e !== document.documentElement && i < 4; e = e.parentElement, i++) {
      parts.unshift(e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + [...e.classList].slice(0, 2).map(c => '.' + c).join(''));
    }
    return parts.join(' > ');
  };
  new PerformanceObserver((list) => {
    for (const e of list.getEntries()) {
      window.__shifts.push({ value: e.value, t: e.startTime, input: e.hadRecentInput, phase: window.__phase,
        sources: (e.sources || []).slice(0, 3).map((s) => describe(s.node)) });
    }
  }).observe({ type: 'layout-shift', buffered: true });
`;

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

/** The web-vitals definition: the largest burst, 1 s gap, 5 s window. */
export function sessionWindowCls(shifts) {
  let best = 0; let current = 0; let first = null; let last = null;
  for (const shift of [...shifts].sort((a, b) => a.t - b.t)) {
    if (shift.input) continue;
    if (first !== null && shift.t - last < 1000 && shift.t - first < 5000) current += shift.value;
    else { current = shift.value; first = shift.t; }
    last = shift.t;
    best = Math.max(best, current);
  }
  return best;
}

const round = value => Math.round(value * 1000) / 1000;

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)];
}

async function routeRequests(context, ctx, state) {
  const bootstrap = readFileSync(join(ctx.appRoot, 'mielenosoitukset_fi/static/vendor/bootstrap/5.3.3/bootstrap.min.css'));
  const local = new URL(ctx.baseUrl).host;
  const api = new URL(ctx.apiUrl).host;
  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.host === api) {
      if (request.method() === 'GET') await sleep(state.filtering ? FILTER_API_DELAY_MS : API_DELAY_MS);
      return route.continue();
    }
    if (url.host === local) {
      if (url.pathname.startsWith('/api/')) return route.fulfill({ status: 204 }); // analytics beacons
      if (request.resourceType() === 'image') await sleep(IMAGE_DELAY_MS);
      return route.continue();
    }
    if (request.url() === BOOTSTRAP) {
      return route.fulfill({ status: 200, body: bootstrap,
        headers: { 'content-type': 'text/css; charset=utf-8', 'access-control-allow-origin': '*' } });
    }
    return route.abort();
  });
}

async function measure(browser, ctx, instance, profile) {
  const context = await browser.newContext({ ...PROFILES[profile], locale: 'fi-FI', timezoneId: 'Europe/Helsinki',
    colorScheme: 'light' });
  const state = { filtering: false };
  try {
    await routeRequests(context, ctx, state);
    const page = await context.newPage();
    await page.addInitScript(OBSERVER);
    await page.goto(`${ctx.baseUrl}${instance.path}`, { waitUntil: 'load', timeout: 30_000 });
    await page.waitForTimeout(API_DELAY_MS + IMAGE_DELAY_MS + SETTLE_MS);
    if (await page.locator('#demo-search').count()) {
      // Before hydration Enter would submit the form natively: a new page, not a filter.
      await page.waitForFunction(
        "Object.keys(document.querySelector('#demo-search')).some(k => k.startsWith('__reactProps'))", null,
        { timeout: 15_000 });
      await page.evaluate("window.__phase = 'filter'");
      state.filtering = true;
      await page.locator('#demo-search').fill('ilmasto');
      await page.keyboard.press('Enter');
      await page.waitForTimeout(FILTER_API_DELAY_MS + IMAGE_DELAY_MS + SETTLE_MS);
    }
    const shifts = await page.evaluate('window.__shifts');
    const load = shifts.filter(shift => shift.phase === 'load');
    const worst = [...load].sort((a, b) => b.value - a.value).slice(0, 2)
      .map(shift => ({ value: round(shift.value), sources: shift.sources }));
    return {
      load: sessionWindowCls(load),
      filter: state.filtering ? sessionWindowCls(shifts.filter(shift => shift.phase === 'filter')) : null,
      worst,
    };
  } finally {
    await context.close();
  }
}

export default async function check(ctx) {
  if (!ctx.apiUrl) throw new Error('ctx.apiUrl (the fixture API base) is required to delay the browser\'s API requests');
  const browser = await chromium.launch();
  const results = [];
  try {
    for (const instance of ctx.instances) {
      for (const profile of Object.keys(PROFILES)) {
        const runs = [];
        for (let run = 0; run < RUNS; run++) runs.push(await measure(browser, ctx, instance, profile));
        const budget = instance.route.CLS ?? null;
        const row = (metric, values, detail) => {
          const value = round(median(values));
          // --compare keys on check|path|metric, so the profile is part of the metric.
          results.push({ route: instance.route.route, path: instance.path, label: instance.label,
            metric: `${metric}_${profile}`, value, unit: 'score', budget,
            status: budget === null ? 'info' : value <= budget ? 'pass' : 'fail',
            detail: { runs: values.map(round), ...detail } });
        };
        const loads = runs.map(run => run.load);
        row('cls', loads, { worst_shifts: runs[loads.indexOf(median(loads))].worst });
        if (runs[0].filter !== null) row('cls_filter', runs.map(run => run.filter), { search: 'ilmasto' });
      }
    }
  } finally {
    await browser.close();
  }
  return { check: 'cls', results };
}
