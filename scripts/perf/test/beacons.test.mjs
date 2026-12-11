// node --test 'scripts/perf/test/*.test.mjs'
// Analytics never leave the browser: the page's beacons are answered in the
// page, and pages close before the browser so nothing escapes on the way out.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { chromium } from 'playwright-core';
import { beaconStubScript, urlGlobMatcher } from '../lib/collector.mjs';
import { launchOptions } from '../lib/mirror.mjs';
import { measure, metrics } from '../lib/measure.mjs';

const config = JSON.parse(readFileSync(new URL('../bench.config.json', import.meta.url), 'utf8'));
const bench = new URL('../bench.mjs', import.meta.url).pathname;

test('every analytics endpoint and the Cloudflare beacon match the blocked URLs', () => {
  const match = urlGlobMatcher(config.blocked_urls);
  for (const name of ['pageview', 'event', 'vitals', 'track_view']) {
    assert.ok(match(`https://mielenosoitukset.fi/api/analytics/${name}`), name);
    assert.ok(match(`http://127.0.0.1:5000/api/analytics/${name}`), name);
  }
  assert.ok(match('https://static.cloudflareinsights.com/beacon.min.js/v8c78df7c7c0f484497ecbca7046644da1771523124516'));
  assert.ok(match('https://mielenosoitukset.fi/cdn-cgi/rum?'));
  assert.ok(!match('https://mielenosoitukset.fi/api/demonstrations?limit=20'));
  assert.ok(!match('https://mielenosoitukset.fi/analytics-ja-tietosuoja'));
  // The stub is plain script text built from the same globs.
  assert.doesNotThrow(() => new Function(beaconStubScript(config.blocked_urls)));
});

test('a sample counts analytics answered in the page, blocked, and sent', () => {
  const analytics = urlGlobMatcher(config.blocked_urls);
  const request = (url, extra = {}) => ({ url, type: 'Fetch', cached: false, ...extra });
  const fields = metrics({ beacons_stubbed: 3, resources: [], url: 'http://127.0.0.1:5000/' }, [
    request('http://127.0.0.1:5000/api/analytics/vitals', { blocked: 'inspector', failed: true }),
    request('http://127.0.0.1:5000/api/analytics/track_view'),
    request('https://cdn2.mielenosoitukset.fi/x.js', { blocked: 'site', siteBlocked: true }),
    request('http://127.0.0.1:5000/api/demonstrations'),
  ], ['mielenosoitukset.fi'], analytics);
  assert.equal(fields.analytics_stubbed, 3);
  assert.equal(fields.analytics_blocked, 1);
  assert.equal(fields.analytics_sent, 1);
});

test('a load whose analytics left the browser is invalid, and only then', async () => {
  // measure() with a stand-in page: a clean 200 load of the requested host, so
  // nothing but the analytics count can make it invalid.
  const url = 'http://127.0.0.1:5000/cities';
  const run = async requests => {
    const page = {
      goto: async () => ({ status: () => 200, headers: () => ({}) }),
      waitForLoadState: async () => {},
      waitForTimeout: async () => {},
      evaluate: async () => ({ url, resources: [], beacons_stubbed: 1 }),
      title: async () => 'Kaupungit – Mielenosoitukset.fi',
    };
    const tracker = { reset() {}, snapshot: () => requests };
    return measure(page, tracker, url, {
      observation: { max_ms: 1000, network_idle_timeout_ms: 10, after_load_quiet_ms: 0 },
      firstPartyDomains: ['mielenosoitukset.fi'], blockedUrls: config.blocked_urls,
    });
  };
  const doc = { url, type: 'Document', cached: false };
  const clean = await run([doc, { url: 'http://127.0.0.1:5000/api/analytics/vitals', type: 'Fetch', cached: false, blocked: 'inspector', failed: true }]);
  assert.equal(clean.invalid, undefined, JSON.stringify(clean));
  assert.equal(clean.analytics_blocked, 1);
  const sent = await run([doc,
    { url: 'http://127.0.0.1:5000/api/analytics/track_view', type: 'Ping', cached: false },
    { url: 'http://127.0.0.1:5000/api/analytics/event', type: 'Fetch', cached: false }]);
  assert.equal(sent.analytics_sent, 2);
  assert.equal(sent.invalid, '2 analytics request(s) left the browser');
});

test('no analytics request reaches the server, during the load or as the page closes', { skip: process.env.PERF_BROWSER_TESTS !== '1' && 'set PERF_BROWSER_TESTS=1 (it starts a browser)' }, async t => {
  const dir = mkdtempSync(join(tmpdir(), 'beacons-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  // The results land in a work tree, as a copy meant to be committed would.
  mkdirSync(join(dir, '.git'));
  // The page beacons on load and again as it goes away, as the site's own
  // pages do (sendBeacon with a keepalive fetch fallback), and with XHR;
  // /marker is not analytics, so it shows that the beacons on the way out
  // were sent at all, and it carries the stub's count from after the XHR.
  // A cold and a warm load in one context: the first document goes away on
  // a live navigation, where its beacons are sent reliably, and the second
  // as the page and the browser close, where they may or may not be.
  const page = `<!doctype html><html lang="fi"><title>Fixture</title><h1>Sivu</h1><script>
    const xhr = url => { const request = new XMLHttpRequest(); request.open('POST', url); request.send('{}'); };
    navigator.sendBeacon('/api/analytics/pageview', '{}');
    fetch('/api/analytics/vitals', { method: 'POST', body: '{}', keepalive: true });
    xhr('/api/analytics/event');
    addEventListener('pagehide', () => {
      navigator.sendBeacon('/api/analytics/track_view', '{}');
      fetch('/api/analytics/event', { method: 'POST', body: '{}', keepalive: true });
      xhr('/api/analytics/vitals');
      navigator.sendBeacon('/marker?stubbed=' + window.__mosoBeacons.stubbed, 'x');
    });
  </script>`;
  const received = [];
  const server = createServer((request, response) => {
    received.push(request.url);
    request.resume();
    if (request.url.startsWith('/marker') || request.url.startsWith('/api/')) { response.writeHead(204); response.end(); return; }
    response.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
    response.end(page);
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => server.close());
  // Not spawnSync: this process serves the page.
  const child = spawn(process.execPath, [bench, '--routes', 'fixture', '--only', '/cities', '--runs', '1', '--warmup-runs', '0',
    '--profiles', 'desktop', '--cache', 'cold,warm', '--label', 'beacons', '--out-dir', dir,
    '--target', `beacons=http://127.0.0.1:${server.address().port}`]);
  let output = '';
  child.stdout.on('data', chunk => { output += chunk; });
  child.stderr.on('data', chunk => { output += chunk; });
  const timer = setTimeout(() => child.kill('SIGKILL'), 120000);
  const status = await new Promise(resolve => child.on('exit', code => resolve(code)));
  clearTimeout(timer);
  // Beacons sent as a page went away may still be in flight.
  const markers = () => received.filter(url => url.startsWith('/marker'));
  for (let waited = 0; waited < 5000 && !markers().length; waited += 250) await new Promise(resolve => setTimeout(resolve, 250));
  await new Promise(resolve => setTimeout(resolve, 1000));
  assert.equal(status, 0, output);
  assert.deepEqual(received.filter(url => url.startsWith('/api/analytics/')), [], `the server received ${received.join(', ')}`);
  assert.ok(markers().length, `the page's beacons on the way out were never sent: ${received.join(', ')}`);
  // 3 on load, then the pagehide beacon, fetch and XHR, all answered in the page.
  for (const marker of markers()) assert.equal(marker, '/marker?stubbed=6');
  const samples = readFileSync(join(dir, readdirSync(dir).find(file => file.endsWith('.ndjson'))), 'utf8').trim().split('\n').map(line => JSON.parse(line));
  assert.deepEqual(samples.map(sample => sample.cache), ['cold', 'warm']);
  const { meta } = JSON.parse(readFileSync(join(dir, readdirSync(dir).find(file => file.endsWith('.json'))), 'utf8'));
  assert.equal(meta.cpu_count, undefined);
  assert.equal(meta.os.split(' ').length, 2, meta.os);
  for (const sample of samples) {
    assert.equal(sample.host_load1, undefined);
    assert.equal(sample.analytics_stubbed, 3, JSON.stringify(sample));
    assert.equal(sample.analytics_sent, 0);
    assert.equal(sample.invalid, undefined);
  }
});

test('the stub alone keeps analytics in the page, with no request blocking behind it', { skip: process.env.PERF_BROWSER_TESTS !== '1' && 'set PERF_BROWSER_TESTS=1 (it starts a browser)' }, async t => {
  const received = [];
  const server = createServer((request, response) => {
    received.push(request.url);
    request.resume();
    if (request.url === '/next') {
      response.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
      response.end('<!doctype html><html lang="fi"><title>Seuraava</title>');
      return;
    }
    if (request.url !== '/') { response.writeHead(204); response.end(); return; }
    response.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
    response.end(`<!doctype html><html lang="fi"><title>Fixture</title><script>
      window.results = [
        navigator.sendBeacon('/api/analytics/pageview', '{}'),
        navigator.sendBeacon('/marker-beacon', 'x'),
      ];
      fetch('/api/analytics/track_view', { method: 'POST', body: '{}', keepalive: true });
      fetch(new Request('/api/analytics/vitals', { method: 'POST', body: '{}' }));
      fetch('/marker-fetch', { method: 'POST', body: 'x', keepalive: true });
      // XHR: asynchronous, synchronous, and a control that must still go out.
      const events = window.xhrEvents = [];
      const async = new XMLHttpRequest();
      async.onreadystatechange = () => events.push('readystatechange ' + async.readyState);
      async.onload = () => events.push('load ' + async.status);
      async.addEventListener('loadend', () => events.push('loadend'));
      async.open('POST', '/api/analytics/event');
      async.setRequestHeader('content-type', 'application/json');
      async.send('{}');
      const sync = new XMLHttpRequest();
      sync.open('POST', '/api/analytics/pageview', false);
      sync.send('{}');
      window.syncStatus = [sync.readyState, sync.status];
      const control = new XMLHttpRequest();
      control.open('POST', '/marker-xhr');
      control.send('x');
      addEventListener('pagehide', () => {
        const request = new XMLHttpRequest();
        request.open('POST', '/api/analytics/event');
        request.send('{}');
        navigator.sendBeacon('/marker-pagehide?stubbed=' + window.__mosoBeacons.stubbed, 'x');
      });
    </script>`);
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => server.close());
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch(launchOptions({ siteBlock: config.live_site.domains }));
  t.after(() => browser.close());
  const context = await browser.newContext();
  await context.addInitScript(beaconStubScript(config.blocked_urls));
  const page = await context.newPage();
  await page.goto(`${base}/`, { waitUntil: 'load' });
  const until = async (urls, ms = 5000) => {
    for (let waited = 0; waited < ms && !urls.every(url => received.includes(url)); waited += 100) await new Promise(resolve => setTimeout(resolve, 100));
  };
  await until(['/marker-beacon', '/marker-fetch', '/marker-xhr']);
  await page.waitForFunction(() => window.xhrEvents.includes('loadend'), null, { timeout: 5000 }).catch(() => {});
  const state = await page.evaluate(() => ({ stubbed: window.__mosoBeacons.stubbed, results: window.results, xhr: window.xhrEvents, sync: window.syncStatus }));
  // A live navigation fires pagehide, where the page sends an XHR and then a
  // marker beacon carrying the stub's count.
  await page.goto(`${base}/next`, { waitUntil: 'load' });
  await until(['/marker-pagehide?stubbed=6']);
  await page.close();
  await context.close();
  assert.deepEqual(state.results, [true, true], 'sendBeacon reports success for a stubbed and a real beacon');
  assert.equal(state.stubbed, 5, JSON.stringify(state));
  // readyState 1 comes from the real open(); the rest from the stub.
  assert.deepEqual(state.xhr, ['readystatechange 1', 'readystatechange 4', 'load 204', 'loadend'], 'the stubbed XHR ends as a 204 with its events');
  assert.deepEqual(state.sync, [4, 204], 'a synchronous XHR ends as a 204 at once');
  assert.ok(['/marker-beacon', '/marker-fetch', '/marker-xhr'].every(url => received.includes(url)), `other requests still go out: ${received.join(', ')}`);
  assert.ok(received.includes('/marker-pagehide?stubbed=6'), `the pagehide XHR was not answered in the page: ${received.join(', ')}`);
  assert.deepEqual(received.filter(url => url.startsWith('/api/analytics/')), [], `the server received ${received.join(', ')}`);
});
