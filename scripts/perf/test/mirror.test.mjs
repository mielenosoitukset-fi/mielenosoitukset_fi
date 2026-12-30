// node --test 'scripts/perf/test/*.test.mjs'
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createServer } from 'node:http';
import { test } from 'node:test';
import { repoRoot } from '../lib/definitions.mjs';
import { readFileSync } from 'node:fs';
import { party } from '../lib/measure.mjs';
import { party as resourceParty } from '../lib/resources.mjs';
import { launchOptions, mirroredUrl, rewriteSiteUrls, siteMirror, sitePatterns, siteUrlRewriter, unresolvableHosts } from '../lib/mirror.mjs';

test('the mirror serves the pinned vendor files and nothing else', () => {
  const mirror = siteMirror(repoRoot);
  const css = mirror.lookup('https://cdn2.mielenosoitukset.fi/vendor/bootstrap/5.3.0/bootstrap.min.css');
  assert.ok(css && css.body.length > 100000);
  assert.match(css.contentType, /text\/css/);
  assert.ok(mirror.lookup('https://cdn2.mielenosoitukset.fi/vendor/web-vitals/6.2.2/web-vitals.iife.js?v=1'));
  assert.equal(mirror.lookup('https://cdn2.mielenosoitukset.fi/default-pfp.jpg'), null);
  assert.deepEqual(sitePatterns(['mielenosoitukset.fi']), [
    '*://mielenosoitukset.fi/*', '*://mielenosoitukset.fi:*', '*://*.mielenosoitukset.fi/*', '*://*.mielenosoitukset.fi:*',
    '*://mielenosoitukset.fi./*', '*://mielenosoitukset.fi.:*', '*://*.mielenosoitukset.fi./*', '*://*.mielenosoitukset.fi.:*']);
  assert.equal(unresolvableHosts(['mielenosoitukset.fi']),
    '--host-resolver-rules=MAP mielenosoitukset.fi ~NOTFOUND,MAP *.mielenosoitukset.fi ~NOTFOUND,MAP mielenosoitukset.fi. ~NOTFOUND,MAP *.mielenosoitukset.fi. ~NOTFOUND');
});

// The rules alone, with no Fetch net in front: a catch-all rule after them
// sends every other name to a local sink, so a name the rules miss shows up
// there instead of being looked up (the sink is proven first with a stray name).
test('the resolver rules alone keep every form of the site\'s names from resolving', { skip: process.env.PERF_BROWSER_TESTS !== '1' && 'set PERF_BROWSER_TESTS=1 (it starts a browser)' }, async t => {
  const { chromium } = await import('playwright-core');
  const hosts = [];
  let connections = 0;
  const sink = createServer((request, response) => {
    hosts.push(request.headers.host);
    response.writeHead(204, { connection: 'close' });
    response.end();
  });
  sink.on('connection', () => { connections++; });
  sink.listen(0, '127.0.0.1');
  await once(sink, 'listening');
  t.after(() => sink.close());
  const { port } = sink.address();
  const browser = await chromium.launch({ args: [`${unresolvableHosts(['mielenosoitukset.fi'])},MAP * 127.0.0.1`] });
  t.after(() => browser.close());
  const page = await browser.newPage();
  const reached = async host => {
    const before = connections;
    await page.goto(`http://${host}:${port}/`, { timeout: 10000 }).catch(() => {});
    return connections - before;
  };
  assert.ok(await reached('gate.example.test') > 0, 'the sink catches a name the rules do not cover');
  for (const host of ['mielenosoitukset.fi', 'mielenosoitukset.fi.', 'cdn2.mielenosoitukset.fi', 'cdn2.mielenosoitukset.fi.',
    'www.mielenosoitukset.fi.', 'API.Mielenosoitukset.FI.']) {
    assert.equal(await reached(host), 0, `${host} resolved: the sink saw ${hosts.join(', ')}`);
  }
});

test('a run off the live site launches the browser with the site unresolvable; a live run does not', () => {
  assert.deepEqual(launchOptions({ siteBlock: ['mielenosoitukset.fi'] }), { headless: true, handleSIGINT: false, handleSIGTERM: false,
    args: ['--host-resolver-rules=MAP mielenosoitukset.fi ~NOTFOUND,MAP *.mielenosoitukset.fi ~NOTFOUND,MAP mielenosoitukset.fi. ~NOTFOUND,MAP *.mielenosoitukset.fi. ~NOTFOUND'] });
  assert.deepEqual(launchOptions({ headed: true, siteBlock: null }).args, []);
  assert.equal(launchOptions({ headed: true }).headless, false);
  // bench.mjs launches with exactly these options and records their args.
  const bench = readFileSync(new URL('../bench.mjs', import.meta.url), 'utf8');
  assert.match(bench, /const browserOptions = launchOptions\(\{ headed: args\.headed, siteBlock \}\);/);
  assert.match(bench, /chromium\.launch\(browserOptions\)/);
  assert.doesNotMatch(bench, /chromium\.launch\((?!browserOptions\))/);
  assert.match(bench, /const siteBlock = liveSpecs\.length \? null : config\.live_site\.domains;/);
});


test('links to the site\'s subdomains are rewritten to the mirror, in whole texts and in streams', async () => {
  const base = 'http://127.0.0.1:5000';
  const html = '<link rel="preload" href="https://cdn2.mielenosoitukset.fi/vendor/bootstrap/5.3.0/bootstrap.min.css">'
    + '<link rel="canonical" href="https://mielenosoitukset.fi/cities">'
    + '<script>{"src":"https:\\/\\/cdn2.mielenosoitukset.fi\\/x.js"}</script>'
    + 'url(https://cdn2.mielenosoitukset.fi/default-pfp.jpg) https://notmielenosoitukset.fi.example/ https://cdn2.mielenosoitukset.fish/';
  const expected = '<link rel="preload" href="http://127.0.0.1:5000/__site-mirror/cdn2/vendor/bootstrap/5.3.0/bootstrap.min.css">'
    + '<link rel="canonical" href="https://mielenosoitukset.fi/cities">'
    + '<script>{"src":"http:\\/\\/127.0.0.1:5000\\/__site-mirror\\/cdn2\\/x.js"}</script>'
    + 'url(http://127.0.0.1:5000/__site-mirror/cdn2/default-pfp.jpg) https://notmielenosoitukset.fi.example/ https://cdn2.mielenosoitukset.fish/';
  assert.equal(rewriteSiteUrls(html, base), expected);
  // Split the same text at every byte boundary: the stream must give the same result.
  const bytes = Buffer.from(html.repeat(3));
  for (const size of [1, 7, 64, 300]) {
    const stream = siteUrlRewriter(base);
    let out = '';
    stream.on('data', chunk => { out += chunk; });
    const done = new Promise(resolve => stream.on('end', resolve));
    for (let at = 0; at < bytes.length; at += size) stream.write(bytes.subarray(at, at + size));
    stream.end();
    await done;
    assert.equal(out, expected.repeat(3), `chunk size ${size}`);
  }
});

test('mirror paths name the subdomain only and map back to the site', () => {
  assert.equal(mirroredUrl('/__site-mirror/cdn2/vendor/a.css?v=1'), 'https://cdn2.mielenosoitukset.fi/vendor/a.css?v=1');
  assert.equal(mirroredUrl('/__site-mirror/a.b/x'), 'https://a.b.mielenosoitukset.fi/x');
  assert.equal(mirroredUrl('/__site-mirror/evil.example%2F/x'), null);
  assert.equal(mirroredUrl('/other/cdn2/x'), null);
  assert.ok(!rewriteSiteUrls('https://cdn2.mielenosoitukset.fi/x', 'http://127.0.0.1:1').includes('mielenosoitukset'));
});

test('the browser safety net fails the site\'s hosts only, never the mirror', () => {
  // Fetch patterns match "*" across "/", so the handler decides by host.
  const site = ['mielenosoitukset.fi'];
  assert.equal(party('https://cdn2.mielenosoitukset.fi/vendor/a.css', site), 'first');
  assert.equal(party('https://mielenosoitukset.fi/', site), 'first');
  assert.equal(party('http://127.0.0.1:5000/__site-mirror/cdn2/vendor/a.css', site), 'third');
  assert.equal(party('http://127.0.0.1:5000/x?u=https://cdn2.mielenosoitukset.fi/a.css', site), 'third');
  // A fully qualified name, a port or capitals are the same host.
  assert.equal(party('https://cdn2.mielenosoitukset.fi./vendor/a.css', site), 'first');
  assert.equal(party('https://MIELENOSOITUKSET.FI:8443/', site), 'first');
  assert.equal(party('https://mielenosoitukset.fi.example.com/', site), 'third');
  assert.equal(resourceParty('https://cdn2.mielenosoitukset.fi./a.css', 'http://127.0.0.1:5000', site), 'first-party');
});
