// node --test 'scripts/perf/test/*.test.mjs'
// Runs that are not on the live site must never reach for it. The browser
// part runs only with PERF_BROWSER_TESTS=1 (on a Mac, through the lab queue).
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { siteContactReason } from '../lib/validity.mjs';

const assertScript = new URL('../assert-no-site-contact.mjs', import.meta.url).pathname;
const bench = new URL('../bench.mjs', import.meta.url).pathname;
const scratch = t => {
  const dir = mkdtempSync(join(tmpdir(), 'site-contact-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
};

test('a load that sent or tried to send a request to the site is invalid', () => {
  assert.equal(siteContactReason({ site_requests: 0 }), null);
  assert.equal(siteContactReason({ site_requests: 0, site_blocked: [] }), null);
  assert.equal(siteContactReason({}), null);
  assert.match(siteContactReason({ site_requests: 2 }), /^reached for the live site: 2 request\(s\) went out and 0 were failed/);
  assert.match(siteContactReason({ site_requests: 0, site_blocked: ['https://cdn2.mielenosoitukset.fi/a.js'] }),
    /1 were failed by the safety net \(first: https:\/\/cdn2\.mielenosoitukset\.fi\/a\.js\)/);
});

test('the result check passes a clean fixture run and fails every kind of site contact', t => {
  const dir = scratch(t);
  const write = (name, meta, samples) => {
    const file = join(dir, `${name}.json`);
    writeFileSync(file, JSON.stringify({ meta, samples }));
    return file;
  };
  const clean = { site_hosts_blocked: true, site_mirror: true, targets: [{ name: 'A' }] };
  const check = (...files) => spawnSync(process.execPath, [assertScript, ...files], { encoding: 'utf8' });
  const ok = check(write('ok', clean, [{ site_requests: 0 }, { site_requests: 0 }]));
  assert.equal(ok.status, 0, ok.stderr);
  assert.match(ok.stdout, /2 loads, 0 requests to the site's hosts/);
  const cases = [
    ['sent', clean, [{ site_requests: 0 }, { site_requests: 1 }], /1 request\(s\) reached the site's hosts/],
    ['blocked', clean, [{ site_requests: 0, site_blocked: ['https://cdn2.mielenosoitukset.fi/x'] }], /safety net failed 1/],
    ['marked', { ...clean, site_contact: 1 }, [{ site_requests: 0 }], /1 load\(s\) were marked/],
    ['unguarded', { targets: [{ name: 'A' }] }, [{ site_requests: 0 }], /did not block the site's hosts/],
    ['live', { ...clean, live_site: { run_id: 'x' } }, [{ site_requests: 0 }], /run against the live site/],
    ['host', { ...clean, targets: [{ name: 'A', refused_connections: [{ host: 'api.mielenosoitukset.fi', port: 443 }] }] }, [{ site_requests: 0 }], /fixture host tried to connect/],
    ['empty', clean, [{ error: 'timeout' }], /no load completed/],
  ];
  for (const [name, meta, samples, message] of cases) {
    const result = check(write(name, meta, samples));
    assert.equal(result.status, 1, name);
    assert.match(result.stderr, message, name);
  }
  assert.equal(check().status, 2);
});

test('a loopback run whose page reaches for the site is invalid and exits 3', { skip: process.env.PERF_BROWSER_TESTS !== '1' && 'set PERF_BROWSER_TESTS=1 (it starts a browser)' }, async t => {
  const dir = scratch(t);
  const page = probe => `<!doctype html><html lang="fi"><title>Fixture</title><h1>Sivu</h1>${probe}`;
  const serve = body => createServer((request, response) => {
    response.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
    response.end(body);
  });
  const clean = serve(page(''));
  const reaching = serve(page('<script src="https://cdn2.mielenosoitukset.fi/probe.js"></script>'));
  for (const server of [clean, reaching]) {
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
  }
  t.after(() => { clean.close(); reaching.close(); });
  // Not spawnSync: this process serves both pages.
  const child = spawn(process.execPath, [bench, '--routes', 'fixture', '--only', '/cities', '--runs', '1', '--warmup-runs', '0',
    '--profiles', 'desktop', '--cache', 'cold', '--label', 'site-contact', '--out-dir', dir,
    '--target', `clean=http://127.0.0.1:${clean.address().port}`, '--target', `reaching=http://127.0.0.1:${reaching.address().port}`]);
  const result = { stdout: '', stderr: '' };
  child.stdout.on('data', chunk => { result.stdout += chunk; });
  child.stderr.on('data', chunk => { result.stderr += chunk; });
  const timer = setTimeout(() => child.kill('SIGKILL'), 120000);
  result.status = await new Promise(resolve => child.on('exit', code => resolve(code)));
  clearTimeout(timer);
  assert.equal(result.status, 3, `${result.stdout}${result.stderr}`);
  const samples = readFileSync(join(dir, readdirSync(dir).find(file => file.endsWith('.ndjson'))), 'utf8').trim().split('\n').map(line => JSON.parse(line));
  const byTarget = Object.fromEntries(samples.map(sample => [sample.target, sample]));
  assert.equal(byTarget.clean.invalid, undefined, JSON.stringify(byTarget.clean));
  assert.equal(byTarget.clean.site_requests, 0);
  // Every sample records the throttle as set and as the page reads it back.
  assert.deepEqual(byTarget.clean.throttle_set, { latency_ms: 40, download_bits_per_s: 10000000, upload_bits_per_s: 10000000, cpu_slowdown: 1 });
  assert.equal(byTarget.clean.throttle_readback?.rtt, 50, JSON.stringify(byTarget.clean.throttle_readback));
  assert.equal(typeof byTarget.clean.host_load1, 'number');
  assert.match(byTarget.reaching.invalid, /^reached for the live site: 0 request\(s\) went out and 1 were failed/);
  assert.deepEqual(byTarget.reaching.site_blocked, ['https://cdn2.mielenosoitukset.fi/probe.js']);
  // The Fetch net failed it before the browser looked the name up (Chromium
  // may add ".Inspector"; the resolver rules would give ERR_NAME_NOT_RESOLVED);
  // the rules stand behind it (recorded below, unit-tested in mirror.test.mjs).
  assert.equal(byTarget.reaching.site_block_errors.length, 1, JSON.stringify(byTarget.reaching.site_block_errors));
  assert.match(byTarget.reaching.site_block_errors[0], /^net::ERR_BLOCKED_BY_CLIENT(\.Inspector)?$/);
  assert.equal(byTarget.clean.site_block_errors, undefined);
  const report = readFileSync(join(dir, readdirSync(dir).find(file => file.endsWith('.md'))), 'utf8');
  assert.match(report, /\*\*Invalid run: 1 load\(s\) reached for the live site\*\*/);
  assert.doesNotMatch(report, /The live site was not contacted/);
  const json = join(dir, readdirSync(dir).find(file => file.endsWith('.json')));
  const meta = JSON.parse(readFileSync(json, 'utf8')).meta;
  assert.equal(meta.site_hosts_blocked, true);
  assert.deepEqual(meta.browser_args, ['--host-resolver-rules=MAP mielenosoitukset.fi ~NOTFOUND,MAP *.mielenosoitukset.fi ~NOTFOUND,MAP mielenosoitukset.fi. ~NOTFOUND,MAP *.mielenosoitukset.fi. ~NOTFOUND']);
  assert.equal(spawnSync(process.execPath, [assertScript, json], { encoding: 'utf8' }).status, 1);
});
