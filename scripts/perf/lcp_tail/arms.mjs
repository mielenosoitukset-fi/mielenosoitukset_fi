// VELOCITY lcp-tail arm bench. One cold (or WARM=1 warm) context per run, frozen
// /demonstrations HTML, document TTFB modelled (route.fulfill bypasses CDP throttling),
// forced ECT so the lazy-load distance matches the profile, analytics beacons aborted.
// Every other request goes to the local mirror (mirror_server.mjs); unknown hosts do not
// resolve and a response from anywhere but 127.0.0.1 fails the run. Never production.
// Usage (from a work directory, see README.md):
//   node arms.mjs <worker> <nworkers> <reps> <profiles,comma> <arms,comma> <out.jsonl>
// Arms: base, eager (first card eager + fetchpriority=high), resized (uploaded originals
// replaced by DEM/w800/ copies in the markup), nofa (Font Awesome webfonts blocked),
// combo (eager+resized), all (eager+resized+nofa); upfirst, upfirst_resized and
// upfirst_webp show the 1.79 MB upload, its 800 px JPEG or its 800 px WebP copy
// (DEM/v1/demo_pics-60809/w800.webp) as the eager first card. JOURNEY=scroll touch-scrolls from
// first paint + 1 s; WARM=1 repeats the load in the same context (see below). Profiles: mobile, extreme, edge, desktop.
import { chromium } from 'playwright-core';
import fs from 'node:fs';
import zlib from 'node:zlib';
import os from 'node:os';

const [,, workerS, nworkersS, repsS, profilesS, armsS, outFile] = process.argv;
// A lab queue stops a job with SIGTERM: stop at once instead of logging the closed browser and looping on.
for (const signal of ['SIGTERM', 'SIGINT']) process.on(signal, () => process.exit(143));
const worker = Number(workerS), nworkers = Number(nworkersS), reps = Number(repsS);
const JOURNEY = process.env.JOURNEY || 'none';
// WARM=1: load the page once in the same context, then measure a second visit. Playwright disables the
// HTTP cache while request routing is on, so this does not yet measure a warm cache.
const WARM = process.env.WARM === '1';
const PROFILES = {
  mobile: { latency: 150, down: 1.6e6, up: 750e3, cpuSlowdown: 4, ect: '4G', max: 40000 },
  extreme: { latency: 400, down: 400e3, up: 400e3, cpuSlowdown: 6, ect: '3G', max: 90000 },
  edge: { latency: 800, down: 128e3, up: 64e3, cpuSlowdown: 6, ect: '2G', max: 120000 },
  desktop: { latency: 40, down: 10e6, up: 10e6, cpuSlowdown: 1, ect: '4G', max: 30000, desktop: true },
};
const UA = 'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Mobile Safari/537.36 VelocityLab-Headless';
const UA_DESKTOP = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36 VelocityLab-Headless';
const BASE_HTML = fs.readFileSync('frozen/demonstrations.html', 'utf8');
// Every request goes to the local mirror (mirror_server.mjs); nothing reaches production.
// Unknown hosts resolve to nothing, and any response not served from 127.0.0.1 fails the run.
const MIRROR_PORT = Number(process.env.MIRROR_PORT || 9443);
const HOST_RULES = [`MAP mielenosoitukset.fi 127.0.0.1:${MIRROR_PORT}`, `MAP cdn2.mielenosoitukset.fi 127.0.0.1:${MIRROR_PORT}`,
  `MAP fonts.googleapis.com 127.0.0.1:${MIRROR_PORT + 1}`, `MAP fonts.gstatic.com 127.0.0.1:${MIRROR_PORT + 2}`, 'MAP * ~NOTFOUND'].join(', ');
const LOCAL_HOSTS = new Set(['mielenosoitukset.fi', 'cdn2.mielenosoitukset.fi', 'fonts.googleapis.com', 'fonts.gstatic.com']);
const GZ = zlib.gzipSync(BASE_HTML).length;
function htmlFor(arm) {
  let html = BASE_HTML;
  // upfirst arms: the first card shows the 1.79 MB upload instead of its generated preview,
  // as on days when the soonest event has an uploaded picture.
  if (arm === 'upfirst' || arm === 'upfirst_resized') html = html.split('DEM/demo_preview-60536.jpg').join('DEM/demo_pics-60809.jpg');
  // upfirst_webp: the first card shows the 800 px WebP copy the image-variant design serves.
  if (arm === 'upfirst_webp') html = html.split('DEM/demo_preview-60536.jpg').join('DEM/v1/demo_pics-60809/w800.webp');
  // resized arms: uploaded originals are replaced by their 800 px copies under DEM/w800/.
  if (arm === 'resized' || arm === 'combo' || arm === 'all' || arm === 'upfirst_resized' || arm === 'upfirst_webp') html = html.replace(/(cdn2\.mielenosoitukset\.fi\/DEM\/)(demo_pics-\d+\.jpg)/g, '$1w800/$2');
  if (!['eager', 'combo', 'all', 'upfirst', 'upfirst_resized', 'upfirst_webp'].includes(arm)) return html;
  const BASE_HTML_ARM = html;
  // First card image only: eager + high priority (the SSR markup has exactly one img per card image).
  const i = BASE_HTML_ARM.indexOf('<div class="demo-card-image"><img ');
  if (i < 0) throw new Error('no card image');
  const j = BASE_HTML_ARM.indexOf('loading="lazy"', i);
  return BASE_HTML_ARM.slice(0, j) + 'loading="eager" fetchpriority="high"' + BASE_HTML_ARM.slice(j + 'loading="lazy"'.length);
}
const schedule = [];
const ARMS = armsS.split(',');
// Rotate the arm order by one each repetition so no arm always runs first; each worker takes every nworkers-th item.
// REP_START continues a series in a later job with the same arm rotation; DEADLINE_MIN stops starting runs before a lab-queue limit.
const REP_START = Number(process.env.REP_START || 0), DEADLINE = Number(process.env.DEADLINE_MIN || 0) * 60000, STARTED = Date.now();
for (let r = REP_START; r < REP_START + reps; r++) for (const p of profilesS.split(',')) for (let k = 0; k < ARMS.length; k++) schedule.push({ r, profile: p, arm: ARMS[(k + r) % ARMS.length] });
const mine = schedule.filter((_, k) => k % nworkers === worker);

for (const item of mine) {
  if (DEADLINE && Date.now() - STARTED > DEADLINE) { console.log('deadline reached; stopping before', JSON.stringify(item)); break; }
  const prof = PROFILES[item.profile];
  // Host load at the start of the run, so a timing claim can be checked against machine contention.
  const load1 = Math.round(os.loadavg()[0] * 10) / 10, cpus = os.cpus().length;
  const browser = await chromium.launch({ args: [`--force-effective-connection-type=${prof.ect}`, `--host-resolver-rules=${HOST_RULES}`,
    // The document is fulfilled in-process (public address space) and its subresources come from loopback.
    '--disable-features=LocalNetworkAccessChecks,BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights,PrivateNetworkAccessRespectPreflightResults'] });
  try {
    const ctx = await browser.newContext(prof.desktop
      ? { ignoreHTTPSErrors: true, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, userAgent: UA_DESKTOP, locale: 'fi-FI', timezoneId: 'Europe/Helsinki' }
      : { ignoreHTTPSErrors: true, viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true, userAgent: UA, locale: 'fi-FI', timezoneId: 'Europe/Helsinki' });
    await ctx.route(/\/api\/analytics\//, r => r.abort());
    const docDelay = Math.round(3 * prof.latency + GZ * 8 / prof.down * 1000);
    await ctx.route('https://mielenosoitukset.fi/demonstrations', async r => {
      await new Promise(res => setTimeout(res, docDelay));
      await r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', headers: { 'cache-control': 'no-store' }, body: htmlFor(item.arm) });
    });
    // Belt and braces: abort anything that is not a mirrored host (data: URLs never reach routing).
    await ctx.route(u => !LOCAL_HOSTS.has(u.hostname), r => r.abort());
    const foreign = [], missing = [];
    ctx.on('response', async resp => {
      const a = await resp.serverAddr().catch(() => null);
      if (a && a.ipAddress !== '127.0.0.1') foreign.push(resp.url());
      if (resp.status() === 404) missing.push(resp.url());
    });
    if (item.arm === 'nofa' || item.arm === 'all') await ctx.route(/\/static\/fa\/webfonts\//, r => r.abort());
    await ctx.addInitScript(() => {
      window.__lab = { lcp: [] };
      new PerformanceObserver(l => { for (const e of l.getEntries()) {
        const card = e.element?.closest?.('.demo-card');
        window.__lab.lcp.push({ t: Math.round(e.startTime), size: e.size, el: e.element ? e.element.tagName.toLowerCase() + (e.element.id ? '#' + e.element.id : '') + (card ? ' card#' + [...document.querySelectorAll('.demo-card')].indexOf(card) : '') : null, url: (e.url || '').split('/').pop() });
      } }).observe({ type: 'largest-contentful-paint', buffered: true });
    });
    const page = await ctx.newPage();
    const cdp = await ctx.newCDPSession(page);
    await cdp.send('Network.enable');
    await cdp.send('Network.emulateNetworkConditions', { offline: false, latency: prof.latency, downloadThroughput: prof.down / 8, uploadThroughput: prof.up / 8 });
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: prof.cpuSlowdown });
    // Done when every card image intersecting the first viewport has loaded (or failed).
    const firstViewportLoaded = () => page.waitForFunction(() => {
      const imgs = [...document.querySelectorAll('.demo-card img')].filter(i => i.getBoundingClientRect().top < innerHeight);
      return document.readyState !== 'loading' && imgs.length > 0 && imgs.every(i => i.complete);
    }, null, { timeout: prof.max, polling: 250 });
    if (WARM) {
      await page.goto('https://mielenosoitukset.fi/demonstrations', { waitUntil: 'load', timeout: prof.max });
      await firstViewportLoaded();
      await page.waitForTimeout(1000);
    }
    const t0 = Date.now();
    await page.goto('https://mielenosoitukset.fi/demonstrations', { waitUntil: 'commit', timeout: 60000 });
    let timedOut = false;
    if (JOURNEY === 'scroll') {
      // Reader who starts scrolling one second after first paint, before the first picture has loaded.
      await page.waitForFunction(() => performance.getEntriesByName('first-contentful-paint').length > 0, null, { timeout: prof.max, polling: 100 });
      await page.waitForTimeout(1000);
      for (let k = 0; k < 10; k++) {
        await cdp.send('Input.synthesizeScrollGesture', { x: 195, y: 650, yDistance: -600, gestureSourceType: 'touch', speed: 2000 }).catch(() => {});
        await page.waitForTimeout(2000);
      }
      await page.waitForFunction(() => { const i = document.querySelector('.demo-card img'); return i && i.complete; }, null, { timeout: prof.max, polling: 250 }).catch(() => { timedOut = true; });
      await page.waitForTimeout(3000);
    }
    // Settle 1 s after the first viewport's card images have loaded.
    if (JOURNEY !== 'scroll') await firstViewportLoaded().catch(() => { timedOut = true; });
    await page.waitForTimeout(1000);
    const data = await page.evaluate(() => {
      const nav = performance.getEntriesByType('navigation')[0];
      const res = performance.getEntriesByType('resource');
      const pick = s => res.filter(r => r.name.includes(s)).map(r => ({ start: Math.round(r.startTime), end: Math.round(r.responseEnd) }));
      return { lab: window.__lab, ttfb: Math.round(nav.responseStart), dcl: Math.round(nav.domContentLoadedEventEnd), fcp: Math.round(performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? -1), ect: navigator.connection?.effectiveType,
        card0: (() => { const u = document.querySelector('.demo-card img')?.currentSrc; const r = res.find(x => x.name === u); return r ? { start: Math.round(r.startTime), end: Math.round(r.responseEnd) } : null; })(),
        imgStarts: res.filter(r => r.initiatorType === 'img').map(r => ({ f: r.name.split('/').pop(), start: Math.round(r.startTime), end: Math.round(r.responseEnd) })),
        fa: pick('/static/fa/webfonts/'), app: pick('/app-assets/assets/app-') };
    });
    const final = data.lab.lcp[data.lab.lcp.length - 1];
    if (foreign.length) throw new Error('non-local response: ' + foreign[0]);
    const row = { ...item, mirror: true, missing, journey: JOURNEY, cache: WARM ? 'warm' : 'cold', load1, cpus, worker, at: new Date().toISOString(), wall: Date.now() - t0, timedOut, docDelay, lcp: final?.t ?? null, lcpEl: final?.el, lcpUrl: final?.url, ttfb: data.ttfb, fcp: data.fcp, dcl: data.dcl, ect: data.ect,
      decomposition: final ? (data.card0 && final.url ? { ttfb: data.ttfb, load_delay: data.card0.start - data.ttfb, load_time: data.card0.end - data.card0.start, render_delay: final.t - data.card0.end } : { ttfb: data.ttfb, render_delay: final.t - data.ttfb }) : null,
      entries: data.lab.lcp, imgStarts: data.imgStarts, fa: data.fa, app: data.app };
    fs.appendFileSync(outFile, JSON.stringify(row) + '\n');
    console.log(`load=${load1} ${item.profile} ${item.arm} r${item.r} lcp=${row.lcp} el=${row.lcpEl} ttfb=${row.ttfb} fcp=${row.fcp} ect=${row.ect} timedOut=${timedOut} imgs=${data.imgStarts.length}`);
  } catch (e) {
    fs.appendFileSync(outFile, JSON.stringify({ ...item, worker, error: String(e).slice(0, 300) }) + '\n');
    console.log('ERR', item, String(e).slice(0, 200));
  } finally { await browser.close(); }
}
