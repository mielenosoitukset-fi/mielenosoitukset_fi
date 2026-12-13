// Local lab stack for critical-rendering-path experiments (VELOCITY).
//
// Serves one or more builds of the public site side by side over HTTP/2 with
// TLS, so baseline and candidate can be loaded alternately under identical
// conditions. Each arm runs its own React host (frontend/server.mjs from that
// checkout) behind a front server that also serves the checkout's /static and
// /app-assets files with gzip, like production. API reads are recorded once
// from the public API into a store and replayed after that, so every run sees
// the same data and production is not loaded by repeated runs.
//
// Images from cdn2.mielenosoitukset.fi are recorded and replayed the same way
// when --cdn-port is given: critpath_bench.py and critpath_parity.py map that
// host to the port and every other *.mielenosoitukset.fi host to nothing, so a
// run after recording sends no request to production. Recording requests carry
// the VELOCITY marker user agent and are logged with a running count, for the
// shared test-window log.
//
// Usage:
//   node scripts/perf/critpath_stack.mjs --store DIR --arm NAME=CHECKOUT:PORT [--arm ...] [--cdn-port 28460] [--offline]
//   --offline answers 404 for anything not yet recorded instead of fetching it.
//   --cdn-file /PATH=FILE serves a local file for that cdn2 path instead of the store, for files
//     that were never recorded and exist in the repository byte for byte, such as the pinned
//     /vendor/bootstrap/5.3.0/bootstrap.min.css (check the SHA-256 in upload_vendor_assets.py).
//     (DIR is a private directory of your own; it is created with mode 0700)
//     [--replay-port 28099] [--internal-port 28090]
//
// Each CHECKOUT must have run `npm run app:build`. The front server uses a
// throwaway self-signed certificate; start Chromium with
// --ignore-certificate-errors. Lab use only: it never forwards writes.
import { spawn, execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { open, realpath } from 'node:fs/promises';
import { createServer as createHttp, request as httpRequest } from 'node:http';
import { createSecureServer } from 'node:http2';
import { extname, join, resolve } from 'node:path';
import { gzipSync } from 'node:zlib';

const args = process.argv.slice(2);
const option = (name) => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : undefined; };
if (!option('--store')) throw new Error('Give --store DIR: a private directory for the replay store');
const store = resolve(option('--store'));
const replayPort = Number(option('--replay-port') ?? 28099);
const cdnPort = option('--cdn-port') ? Number(option('--cdn-port')) : null;
const offline = args.includes('--offline');
const cdnFiles = new Map();
for (let i = 0; i < args.length; i += 1) {
  if (args[i] !== '--cdn-file') continue;
  const match = /^(\/[^=]+)=(.+)$/.exec(args[i + 1] ?? '');
  if (!match) throw new Error(`--cdn-file wants /PATH=FILE, got ${JSON.stringify(args[i + 1])}`);
  cdnFiles.set(match[1], readFileSync(resolve(match[2])));
}
// Each arm's React host listens on internalBase + arm index.
const internalBase = Number(option('--internal-port') ?? 28090);
const arms = [];
for (let i = 0; i < args.length; i += 1) {
  if (args[i] !== '--arm') continue;
  const match = /^([\w-]+)=(.+):(\d+)$/.exec(args[i + 1] ?? '');
  if (!match) throw new Error(`Bad --arm ${args[i + 1]}; expected NAME=CHECKOUT:PORT`);
  arms.push({ name: match[1], checkout: resolve(match[2]), port: Number(match[3]) });
}
if (!arms.length) throw new Error('Give at least one --arm NAME=CHECKOUT:PORT');
mkdirSync(store, { recursive: true, mode: 0o700 });

const UPSTREAMS = { goapi: 'https://api.mielenosoitukset.fi/api', site: 'https://mielenosoitukset.fi', cdn2: 'https://cdn2.mielenosoitukset.fi' };
// Marker of authorized VELOCITY test traffic (production testing protocol, 11 Dec 2026).
const MARKER = 'moso-velocity-lab/critpath';
let recorded = 0;
let lastUpstream = 0;
async function politeFetch(url, accept) {
  // At most one upstream request per second; misses only happen while recording.
  const wait = lastUpstream + 1000 - Date.now();
  if (wait > 0) await new Promise((r) => setTimeout(r, wait));
  lastUpstream = Date.now();
  recorded += 1;
  return fetch(url, { headers: { Accept: accept, 'User-Agent': MARKER }, redirect: 'manual' });
}

async function replay(kind, pathAndQuery) {
  const upstream = `${UPSTREAMS[kind]}${pathAndQuery}`;
  const file = join(store, `${createHash('sha1').update(upstream).digest('hex')}.json`);
  try {
    return JSON.parse(readFileSync(file, 'utf8'));
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  const binary = kind === 'cdn2';
  if (offline) return { url: upstream, status: 404, type: 'text/plain', body: '', binary: false };
  const response = await politeFetch(upstream, binary ? 'image/avif,image/webp,image/*,*/*;q=0.8' : 'application/json');
  if (response.headers.get('cf-mitigated') || response.status === 403) {
    // A challenge page must never become a recording; stop as the protocol requires.
    console.error('production answered with a challenge; stopping', response.status, JSON.stringify(upstream));
    process.exit(3);
  }
  let body = binary ? Buffer.from(await response.arrayBuffer()).toString('base64') : await response.text();
  if (kind === 'site' && pathAndQuery.startsWith('/api/session')) {
    // Never send lab page views to the production Matomo.
    try { body = JSON.stringify({ ...JSON.parse(body), matomo_enabled: false }); } catch { /* keep */ }
  }
  const entry = { url: upstream, status: response.status, type: response.headers.get('content-type') ?? 'application/json',
    location: response.headers.get('location'), cacheControl: response.headers.get('cache-control'),
    allowOrigin: response.headers.get('access-control-allow-origin'), binary, body };
  // 'wx': never overwrite a recording made by a concurrent request.
  try { writeFileSync(file, JSON.stringify(entry), { flag: 'wx', mode: 0o600 }); } catch (error) { if (error.code !== 'EEXIST') throw error; }
  console.log(new Date().toISOString(), 'recorded', recorded, response.status, JSON.stringify(upstream));
  return entry;
}

const replayServer = createHttp(async (req, res) => {
  const url = new URL(req.url, 'http://replay');
  const [, kind, ...rest] = url.pathname.split('/');
  try {
    const target = kind === 'session' ? ['site', `/api/session${url.search}`]
      : UPSTREAMS[kind] ? [kind, `/${rest.join('/')}${url.search}`] : null;
    if (!target || req.method !== 'GET') { res.writeHead(req.method === 'GET' ? 404 : 204); res.end(); return; }
    const entry = await replay(...target);
    res.writeHead(entry.status, { 'Content-Type': entry.type, 'Cache-Control': 'no-store',
      ...(entry.location ? { Location: entry.location } : {}) });
    res.end(entry.body);
  } catch (error) {
    console.error('replay failed', JSON.stringify(url.pathname), error);
    res.writeHead(502); res.end();
  }
});
replayServer.listen(replayPort, '127.0.0.1');

const certDir = join(store, '.tls');
if (!existsSync(join(certDir, 'key.pem'))) {
  mkdirSync(certDir, { recursive: true, mode: 0o700 });
  execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '30', '-subj', '/CN=127.0.0.1',
    '-keyout', join(certDir, 'key.pem'), '-out', join(certDir, 'cert.pem')], { stdio: 'ignore' });
}
const tls = { key: readFileSync(join(certDir, 'key.pem')), cert: readFileSync(join(certDir, 'cert.pem')), allowHTTP1: true };

const TYPES = { '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.ico': 'image/x-icon',
  '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf', '.map': 'application/json' };
const COMPRESSIBLE = new Set(['.js', '.css', '.json', '.svg', '.map', '.ttf']);
const gzipCache = new Map();

async function sendFile(res, base, relative, cacheControl, acceptsGzip, ifNoneMatch) {
  const root = await realpath(base);
  const file = await realpath(resolve(base, decodeURIComponent(relative))).catch(() => null);
  if (!file || !file.startsWith(`${root}/`)) { res.writeHead(404); res.end(); return; }
  // Check and read through one handle, so the file cannot change in between.
  const handle = await open(file, 'r').catch(() => null);
  if (!handle) { res.writeHead(404); res.end(); return; }
  let body;
  try {
    if (!(await handle.stat()).isFile()) { res.writeHead(404); res.end(); return; }
    body = await handle.readFile();
  } finally {
    await handle.close();
  }
  const ext = extname(file);
  const headers = { 'Content-Type': TYPES[ext] ?? 'application/octet-stream', 'Cache-Control': cacheControl };
  // A validator, as Apache sends in production: a no-cache file is revalidated with a 304, not downloaded again.
  const gzipped = acceptsGzip && COMPRESSIBLE.has(ext);
  headers.ETag = `"${createHash('sha1').update(body).digest('hex').slice(0, 16)}${gzipped ? '-gzip' : ''}"`;
  if (ifNoneMatch && ifNoneMatch.split(',').map((tag) => tag.trim()).includes(headers.ETag)) {
    res.writeHead(304, { 'Cache-Control': cacheControl, ETag: headers.ETag });
    res.end();
    return;
  }
  if (gzipped) {
    if (!gzipCache.has(file)) gzipCache.set(file, gzipSync(body, { level: 6 }));
    body = gzipCache.get(file);
    headers['Content-Encoding'] = 'gzip';
  }
  headers['Content-Length'] = body.length;
  res.writeHead(200, headers);
  res.end(body);
}

function proxyTo(port, req, res, acceptsGzip, prefix = '') {
  const upstream = httpRequest({ host: '127.0.0.1', port, path: prefix + req.url, method: 'GET',
    headers: { Accept: req.headers.accept ?? '*/*', ...(req.headers.cookie ? { Cookie: req.headers.cookie } : {}) } }, (up) => {
    const chunks = [];
    up.on('data', (c) => chunks.push(c));
    up.on('end', () => {
      let body = Buffer.concat(chunks);
      const headers = {};
      for (const name of ['content-type', 'cache-control', 'location', 'vary']) if (up.headers[name]) headers[name] = up.headers[name];
      if (acceptsGzip && body.length > 0) { body = gzipSync(body, { level: 6 }); headers['content-encoding'] = 'gzip'; }
      headers['content-length'] = body.length;
      res.writeHead(up.statusCode ?? 502, headers);
      res.end(body);
    });
  });
  upstream.on('error', () => { res.writeHead(502); res.end(); });
  upstream.end();
}

if (cdnPort) {
  // cdn2.mielenosoitukset.fi, replayed: the bench maps the host here.
  createSecureServer(tls, async (req, res) => {
    try {
      if (req.method !== 'GET' && req.method !== 'HEAD') { res.writeHead(405); res.end(); return; }
      const url = new URL(req.url, UPSTREAMS.cdn2);
      const local = cdnFiles.get(url.pathname);
      const entry = local
        ? { status: 200, type: TYPES[extname(url.pathname)] ?? 'application/octet-stream', allowOrigin: '*',
            binary: true, body: local.toString('base64') }
        : await replay('cdn2', `${url.pathname}${url.search}`);
      const headers = { 'content-type': entry.type, 'cache-control': entry.cacheControl ?? 'public, max-age=86400' };
      if (entry.location) headers.location = entry.location;
      // crossorigin loads (the baseline's Bootstrap) need the upstream CORS answer.
      if (entry.allowOrigin) headers['access-control-allow-origin'] = entry.allowOrigin;
      let body = entry.binary ? Buffer.from(entry.body, 'base64') : Buffer.from(entry.body ?? '');
      // The CDN compresses text like the front servers do; without this the baseline's cdn2
      // stylesheet would cost its raw size on the throttled link.
      if (/\bgzip\b/.test(req.headers['accept-encoding'] ?? '') && body.length > 0
          && /^(text\/|application\/(javascript|json))/.test(entry.type)) {
        body = gzipSync(body, { level: 6 });
        headers['content-encoding'] = 'gzip';
        headers.vary = 'accept-encoding';
      }
      res.writeHead(entry.status, headers);
      res.end(body);
    } catch (error) {
      console.error('cdn replay failed', JSON.stringify(req.url), error);
      res.writeHead(502); res.end();
    }
  }).listen(cdnPort, '127.0.0.1', () => console.log(`cdn2: https://127.0.0.1:${cdnPort} (replayed)`));
}

const children = [];
for (const [index, arm] of arms.entries()) {
  const internal = internalBase + index;
  const origin = `https://127.0.0.1:${arm.port}`;
  const child = spawn(process.execPath, [join(arm.checkout, 'frontend', 'server.mjs')], {
    env: { ...process.env, APP_PORT: String(internal), APP_ORIGIN: origin,
      PUBLIC_API_BASE: `${origin}/goapi`, PUBLIC_API_LOCAL: `http://127.0.0.1:${replayPort}/goapi`,
      SESSION_URL: `http://127.0.0.1:${replayPort}/session`, PUBLIC_LOCKDOWN_OVERRIDE_FILE: join(store, 'no-lockdown') },
    stdio: ['ignore', 'inherit', 'inherit'],
  });
  children.push(child);
  const staticDir = join(arm.checkout, 'mielenosoitukset_fi', 'static');
  const assetsDir = join(arm.checkout, 'frontend', 'dist', 'client');
  createSecureServer(tls, async (req, res) => {
    const url = new URL(req.url, origin);
    const acceptsGzip = /\bgzip\b/.test(req.headers['accept-encoding'] ?? '');
    try {
      if (req.method !== 'GET' && req.method !== 'HEAD') { res.writeHead(204); res.end(); return; }
      if (url.pathname.startsWith('/static/')) {
        await sendFile(res, staticDir, url.pathname.slice('/static/'.length), 'no-cache', acceptsGzip, req.headers['if-none-match']); return;
      }
      if (url.pathname.startsWith('/app-assets/')) {
        await sendFile(res, assetsDir, url.pathname.slice('/app-assets/'.length), 'public, max-age=31536000, immutable', acceptsGzip,
          req.headers['if-none-match']); return;
      }
      if (url.pathname.startsWith('/goapi/')) { proxyTo(replayPort, req, res, acceptsGzip); return; }
      if (url.pathname.startsWith('/api/')) { proxyTo(replayPort, req, res, acceptsGzip, '/site'); return; }
      if (url.pathname === '/manifest.json' || url.pathname === '/favicon.ico') { res.writeHead(404); res.end(); return; }
      proxyTo(internal, req, res, acceptsGzip);
    } catch (error) {
      console.error(arm.name, url.pathname, error);
      if (!res.headersSent) res.writeHead(500);
      res.end();
    }
  }).listen(arm.port, '127.0.0.1', () => console.log(`${arm.name}: ${origin} <- ${arm.checkout}`));
}

const stop = () => { for (const child of children) child.kill('SIGTERM'); process.exit(0); };
process.on('SIGINT', stop);
process.on('SIGTERM', stop);
