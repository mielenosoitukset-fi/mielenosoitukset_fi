// node --test 'scripts/perf/test/*.test.mjs'
// The fixture host may connect to loopback addresses only (fixtures/loopback-only.mjs).
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { pathToFileURL } from 'node:url';
import { repoRoot } from '../lib/definitions.mjs';
import { connectTarget, isLoopbackHost } from '../fixtures/loopback.mjs';
import { assertLoopbackUrls } from '../fixtures/stack.mjs';

const guard = pathToFileURL(new URL('../fixtures/loopback-only.mjs', import.meta.url).pathname).href;
const scratch = t => {
  const dir = mkdtempSync(join(tmpdir(), 'loopback-guard-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
};
const refused = log => (existsSync(log) ? readFileSync(log, 'utf8').trim().split('\n').filter(Boolean).map(line => JSON.parse(line)) : []);

test('loopback addresses and connect arguments are read the way Node passes them', () => {
  for (const host of ['localhost', '127.0.0.1', '127.1.2.3', '::1', '[::1]', '::ffff:127.0.0.1']) assert.ok(isLoopbackHost(host), host);
  for (const host of ['api.mielenosoitukset.fi', 'mielenosoitukset.fi', 'cdn2.mielenosoitukset.fi', 'API.MIELENOSOITUKSET.FI', 'mielenosoitukset.fi.', 'localhost.mielenosoitukset.fi', '127.0.0.1.mielenosoitukset.fi', '192.0.2.1', '10.0.0.1', '::ffff:192.0.2.1', 'localhost.example.com', '127.0.0.1.nip.io']) {
    assert.ok(!isLoopbackHost(host), host);
  }
  assert.deepEqual(connectTarget([{ host: 'a.example', port: 443 }]), { host: 'a.example', port: 443 });
  assert.deepEqual(connectTarget([[{ host: 'a.example', port: 80 }, () => {}]]), { host: 'a.example', port: 80 });
  assert.deepEqual(connectTarget([[{ port: 80 }, null]]), { host: 'localhost', port: 80 });
  assert.deepEqual(connectTarget([8080, '192.0.2.1']), { host: '192.0.2.1', port: 8080 });
  assert.deepEqual(connectTarget([{ path: '/tmp/x.sock' }]), { path: '/tmp/x.sock' });
  assert.deepEqual(connectTarget(['/tmp/x.sock']), { path: '/tmp/x.sock' });
});

test('the fixture host is given loopback API URLs only', () => {
  assert.doesNotThrow(() => assertLoopbackUrls({ PUBLIC_API_BASE: 'http://127.0.0.1:4000/api', SESSION_URL: 'http://localhost:1/s' }));
  for (const value of [undefined, '', 'https://api.mielenosoitukset.fi/api', 'http://192.0.2.1/api', 'not a url']) {
    assert.throws(() => assertLoopbackUrls({ PUBLIC_API_BASE: value }), /PUBLIC_API_BASE for the fixture host is .*: it must be a loopback URL/);
  }
});

test('under the guard, fetch, http, https and net reach loopback only, refusals are logged before any lookup', async t => {
  const dir = scratch(t);
  const log = join(dir, 'refused.ndjson');
  const server = createServer(socket => socket.end('HTTP/1.1 200 OK\r\ncontent-length: 2\r\nconnection: close\r\n\r\nok'));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => server.close());
  const script = join(dir, 'probe.mjs');
  writeFileSync(script, `
    import https from 'node:https'; import net from 'node:net';
    const outcome = async promise => { try { await promise; return 'ok'; } catch (error) { const text = error.message + ' ' + (error.cause?.message ?? ''); return text.includes('loopback addresses only') ? 'refused' : 'other: ' + text; } };
    const once = make => new Promise((resolve, reject) => { const it = make(); it.once('error', reject); it.once('connect', () => { it.destroy(); resolve(); }); it.once('response', response => { response.resume(); resolve(); }); });
    const results = {
      loopback: await outcome(fetch('http://127.0.0.1:${server.address().port}/').then(response => response.text())),
      fetchApi: await outcome(fetch('https://api.example.invalid/api/health')),
      httpsGet: await outcome(once(() => https.get('https://cdn.example.invalid/x.js'))),
      netConnect: await outcome(once(() => net.connect(9, '192.0.2.1'))),
    };
    console.log(JSON.stringify(results));`);
  const started = Date.now();
  // Not spawnSync: this process serves the loopback request.
  const child = spawn(process.execPath, ['--import', guard, script], { env: { ...process.env, PERF_REFUSED_CONNECTIONS_LOG: log } });
  const result = { stdout: '', stderr: '' };
  child.stdout.on('data', chunk => { result.stdout += chunk; });
  child.stderr.on('data', chunk => { result.stderr += chunk; });
  const timer = setTimeout(() => child.kill('SIGKILL'), 20000);
  result.status = await new Promise(resolve => child.on('exit', code => resolve(code)));
  clearTimeout(timer);
  assert.equal(result.status, 0, result.stderr);
  assert.ok(Date.now() - started < 10000, 'refusals do not wait for a network');
  assert.deepEqual(JSON.parse(result.stdout.trim().split('\n').at(-1)), { loopback: 'ok', fetchApi: 'refused', httpsGet: 'refused', netConnect: 'refused' });
  assert.deepEqual(refused(log).map(({ host, port }) => `${host}:${port}`).sort(), ['192.0.2.1:9', 'api.example.invalid:443', 'cdn.example.invalid:443']);
});

const built = existsSync(join(repoRoot, 'frontend/dist/client/.vite/manifest.json'));
test('the guard stops the host when it cannot catch a connection out', async t => {
  // A preload ahead of the guard keeps Socket#connect from being replaced, as a
  // Node version with another network path would look to the guard. Its test
  // connections go to TEST-NET (192.0.2.1), which leads nowhere.
  const dir = scratch(t);
  const pin = join(dir, 'pin-connect.mjs');
  writeFileSync(pin, "import net from 'node:net';\nconst real = net.Socket.prototype.connect;\nObject.defineProperty(net.Socket.prototype, 'connect', { get: () => real, set() {}, configurable: true });\n");
  const start = args => new Promise(resolve => {
    const child = spawn(process.execPath, [...args, '-e', 'console.log("started")']);
    let out = '';
    child.stdout.on('data', chunk => { out += chunk; });
    child.stderr.on('data', chunk => { out += chunk; });
    child.on('exit', code => resolve({ code, out }));
  });
  const [pinned, shipped] = await Promise.all([start(['--import', pathToFileURL(pin).href, '--import', guard]), start(['--import', guard])]);
  assert.equal(pinned.code, 70, pinned.out);
  assert.doesNotMatch(pinned.out, /started/);
  assert.match(pinned.out, /the loopback guard caught 0 of 2 test connections; the fixture host does not start/);
  assert.equal(shipped.code, 0, shipped.out);
  assert.match(shipped.out, /^started$/m);
});

// Without the API URL frontend/server.mjs has no default and refuses to start,
// so it cannot reach production at all.
test('the React host with no API base set refuses to start', { timeout: 30000 }, async () => {
  const host = spawn(process.execPath, ['--import', guard, join(repoRoot, 'frontend/server.mjs')], {
    env: { PATH: process.env.PATH, APP_PORT: '0', APP_ADDR: '127.0.0.1', TZ: 'Europe/Helsinki' },
    stdio: ['ignore', 'ignore', 'pipe'],
  });
  let err = '';
  host.stderr.on('data', chunk => { err += chunk; });
  const code = await new Promise(resolve => host.on('exit', resolve));
  assert.notEqual(code, 0);
  assert.match(err, /PUBLIC_API_BASE is not set/);
});

// With a production base set by mistake the host goes there directly; the
// guard refuses the site's hosts, because no name of the site is loopback.
for (const [name, apiEnv] of [
  ['with a production API base set by mistake', { PUBLIC_API_BASE: 'https://api.mielenosoitukset.fi/api', PUBLIC_API_LOCAL: 'https://mielenosoitukset.fi/api' }],
]) test(`the React host ${name} fails closed instead of reaching the production API`, { skip: !built && 'needs a client build (npm run app:build)', timeout: 60000 }, async t => {
  const dir = scratch(t);
  const log = join(dir, 'refused.ndjson');
  const probe = createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const { port } = probe.address();
  await new Promise(resolve => probe.close(resolve));
  const host = spawn(process.execPath, ['--import', guard, join(repoRoot, 'frontend/server.mjs')], {
    env: { ...apiEnv, PATH: process.env.PATH, APP_PORT: String(port), APP_ADDR: '127.0.0.1', APP_ORIGIN: 'https://mielenosoitukset.fi',
      STATIC_DIR: join(repoRoot, 'mielenosoitukset_fi/static'), PUBLIC_LOCKDOWN_OVERRIDE_FILE: join(dir, 'no-override'),
      TZ: 'Europe/Helsinki', PERF_REFUSED_CONNECTIONS_LOG: log },
    stdio: ['ignore', 'ignore', 'ignore'],
  });
  t.after(() => host.kill('SIGKILL'));
  const base = `http://127.0.0.1:${port}`;
  for (const deadline = Date.now() + 20000; ;) {
    try { if ((await fetch(`${base}/health`)).ok) break; } catch { /* not listening yet */ }
    assert.ok(Date.now() < deadline, 'the host did not start');
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  for (const path of ['/demonstrations', '/cities']) await (await fetch(`${base}${path}`)).text();
  const hosts = new Set(refused(log).map(({ host }) => host));
  assert.ok([...hosts].some(name => /(^|\.)mielenosoitukset\.fi$/.test(name)), `refused: ${[...hosts].join(', ') || 'nothing'}`);
  assert.ok([...hosts].every(name => !isLoopbackHost(name)));
});
