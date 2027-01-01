// A local public stack for deterministic checks: the real React host
// (frontend/server.mjs, after `npm run app:build`) in front of a fake public API
// and session endpoint. No database or credentials. The server render and the
// browser both read the fixture API (PUBLIC_API_LOCAL and PUBLIC_API_BASE), and
// the host runs with loopback-only.mjs, which refuses any connection that is not
// to a loopback address, so no request reaches the production API.
//
// Addresses:
// - baseUrl is the host as it is, for byte-exact checks.
// - compressedUrl is a gzip proxy, as production compresses at the edge. It
//   also rewrites links to the site's subdomains (cdn2) in text responses to
//   mirrorUrl, so a browser on compressedUrl sends nothing to the live site.
//   Third-party fonts still load.
// - mirrorUrl is a separate local origin, as cdn2 is a separate host, that
//   answers the mirrored files (lib/mirror.mjs) with cdn2's caching headers.
//
// `targetUser` starts the host as another user of this machine, through sudo:
// on the lab runner, the user that built it.
//
// The fixture data is synthetic. Event titles carry FIXTURE_MARK so a check can
// tell server-rendered event text from shell copy.
import { createServer, request } from 'node:http';
import { createGzip, gzipSync } from 'node:zlib';
import { mirroredUrl, siteMirror, siteUrlRewriter } from '../lib/mirror.mjs';
import { execFileSync, spawn, spawnSync } from 'node:child_process';
import { chmodSync, closeSync, constants, copyFileSync, existsSync, fstatSync, mkdtempSync, openSync, readFileSync, readSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { isLoopbackHost } from './loopback.mjs';

export const FIXTURE_MARK = 'Velocity-testitapahtuma';

/**
 * The commit an app root was built from: its git checkout's HEAD, or else the
 * .lab-commit file a lab runner's build user writes after building an
 * unpacked commit (a full commit id), or null. With `unpacked`, only that file
 * is read, and only when it is a regular file of the expected size.
 */
export function appCommit(appRoot, { unpacked = false } = {}) {
  if (!unpacked) try {
    return execFileSync('git', ['-C', appRoot, 'rev-parse', 'HEAD'], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
  } catch { /* not a checkout */ }
  let file;
  try {
    file = openSync(join(appRoot, '.lab-commit'), constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    const stat = fstatSync(file);
    if (!stat.isFile() || stat.size > 64) return null;
    const bytes = Buffer.alloc(64);
    const sha = bytes.toString('utf8', 0, readSync(file, bytes, 0, 64, 0)).trim();
    return /^[0-9a-f]{40}$/.test(sha) ? sha : null;
  } catch { return null; } finally { if (file !== undefined) closeSync(file); }
}
export const FIXTURE_IDS = {
  plain: '6750aa000000000000000001',
  withImage: '6750aa000000000000000002',
  cancelled: '6750aa000000000000000003',
  longText: '6750aa000000000000000004',
  seriesParent: '6750aa000000000000000100',
  seriesChild: '6750aa000000000000000101',
  organization: '6750aa000000000000000200',
};

const day = offset => new Date(Date.UTC(2030, 0, 15) + offset * 86_400_000).toISOString().slice(0, 10);

function listingRow(index) {
  const id = `6750aa0000000000000010${String(index).padStart(2, '0')}`;
  return {
    _id: id, title: `${FIXTURE_MARK} ${index}`, slug: `velocity-testitapahtuma-${index}`,
    date: day(index), start_time: '12:00', end_time: '14:00', city: 'Helsinki',
    address: `Testikatu ${index}`, tags: ['ilmasto', 'rauha'], cancelled: false,
    detail_url: `/demonstration/${id}`, preview_image: null,
  };
}

function detailDoc(identifier) {
  const base = {
    _id: identifier, title: `${FIXTURE_MARK} yksityiskohta`, description: '<p>Kuvaus.</p>',
    slug: identifier, running_number: 4242, date: day(10), start_time: '14:00', end_time: '15:00',
    cancelled: false, city: 'Helsinki', address: 'Testikatu 1', preview_image: null, parent: null,
    tags: ['ilmasto', 'rauha'],
    organizers: [{ name: 'Velocity-testijärjestö', organization_id: FIXTURE_IDS.organization, is_private: false }],
  };
  if (identifier === FIXTURE_IDS.withImage) {
    base.img = '/static/images/og-default.jpg';
    base.cover_picture = '/static/images/og-default.jpg';
    base.preview_image = '/static/images/og-default.jpg';
    base.gallery_images = ['/static/images/og-default.jpg'];
  }
  if (identifier === FIXTURE_IDS.cancelled) base.cancelled = true;
  if (identifier === FIXTURE_IDS.longText) base.description = `<p>${'Pitkä kuvaus. '.repeat(400)}</p>`;
  if (identifier === FIXTURE_IDS.seriesChild) base.parent = FIXTURE_IDS.seriesParent;
  return base;
}

function apiHandler(cityCatalog) {
  const rows = Array.from({ length: 12 }, (_, index) => listingRow(index + 1));
  return (req, res) => {
    const url = new URL(req.url, 'http://api.test');
    // Browsers on the stack call this API cross-origin, as they call the real one.
    const cors = { 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': '*', 'Access-Control-Allow-Methods': 'GET, OPTIONS' };
    if (req.method === 'OPTIONS') { res.writeHead(204, cors); res.end(); return; }
    const send = (status, body) => {
      res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', ...cors });
      res.end(JSON.stringify(body));
    };
    const path = url.pathname.replace(/^\/api/, '');
    if (path === '/public-status') return send(200, { available: true });
    if (path === '/session') {
      return send(200, { authenticated: false, name: null, locale: 'fi', locales: [{ code: 'fi', name: 'Suomi' }],
        role: 'guest', site_analytics_enabled: true, matomo_enabled: false });
    }
    if (path === '/home') return send(200, { events: rows.slice(0, 6), recommended: false });
    if (path === '/demonstrations') {
      return send(200, { page: 1, per_page: 12, total: rows.length, total_pages: 1, result_start: 1,
        result_end: rows.length, results: rows });
    }
    if (path === '/cities') {
      return send(200, { day: day(0), cities: cityCatalog.map(city => ({ ...city, demo_count: 5, today_count: 1, upcoming_count: 3 })) });
    }
    const adminStatus = /^\/cities\/[^/]+\/admin-status$/.exec(path);
    if (adminStatus) return send(200, { status: 'team' });
    const calendar = /^\/calendar\/(\d{4})(?:\/(\d{1,2}))?$/.exec(path);
    if (calendar) {
      const year = Number(calendar[1]);
      const month = Number(calendar[2] ?? 0);
      const first = `${year}-${String(month || 1).padStart(2, '0')}`;
      return send(200, { year, month, total: 6, days: [{ date: `${first}-10`, count: 2 }, { date: `${first}-20`, count: 4 }] });
    }
    const organization = /^\/organizations\/([a-f\d]{24})$/.exec(path);
    if (organization) {
      if (organization[1] !== FIXTURE_IDS.organization) return send(404, { error: 'organization not found' });
      return send(200, { _id: FIXTURE_IDS.organization, name: 'Velocity-testijärjestö', description: 'Julkinen kuvaus',
        email: '', website: '', logo: '', verified: true, social_media_links: {} });
    }
    const series = /\/series\/([a-f\d]{24})$/.exec(path);
    if (series) {
      if (series[1] !== FIXTURE_IDS.seriesParent) return send(404, { error: 'series not found' });
      return send(200, { id: FIXTURE_IDS.seriesParent, occurrences: [
        { id: FIXTURE_IDS.seriesChild, slug: 'velocity-sarja-1', date: day(10), start_time: '14:00', end_time: '15:00', cancelled: false },
        { id: '6750aa000000000000000102', slug: 'velocity-sarja-2', date: day(17), start_time: '14:00', end_time: '15:00', cancelled: false },
      ] });
    }
    const detail = /^\/demonstrations\/([^/]+)$/.exec(path);
    if (detail) return send(200, detailDoc(decodeURIComponent(detail[1])));
    return send(404, { error: 'not in fixture' });
  };
}

async function listen(server) {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return `http://127.0.0.1:${server.address().port}`;
}

async function freePort() {
  const probe = createServer();
  const url = await listen(probe);
  await new Promise(resolve => probe.close(resolve));
  return Number(new URL(url).port);
}

/**
 * Start the stack. `appRoot` is a checkout whose frontend has been built; the
 * fixture data and this script come from the caller's checkout, so a base and a
 * candidate build are measured by the same code.
 */
/** Throws unless every URL in the map points at a loopback address. */
export function assertLoopbackUrls(urls) {
  for (const [name, value] of Object.entries(urls)) {
    let host = null;
    try { host = new URL(value).hostname; } catch { /* not a URL */ }
    if (!host || !isLoopbackHost(host)) {
      throw new Error(`${name} for the fixture host is ${value || 'unset'}: it must be a loopback URL, so the host never reaches the live site`);
    }
  }
}

const fixtures = dirname(fileURLToPath(import.meta.url));

/** The command prefix that runs a program as another user, with none of the caller's environment. */
const asUser = (user, env = {}) => ['-n', '-H', '-u', user, '--', '/usr/bin/env', '-i', ...Object.entries(env).map(([name, value]) => `${name}=${value}`)];

/**
 * Connections in the log loopback-only.mjs writes, oldest first. A line that
 * is not one of its records counts as a connection to "unreadable", so the run
 * is still voided. At most the first MiB is read.
 */
export function readRefusedLog(path) {
  const LIMIT = 1024 * 1024;
  let text;
  let file;
  try {
    file = openSync(path, 'r');
    const bytes = Buffer.alloc(Math.min(fstatSync(file).size, LIMIT));
    text = bytes.toString('utf8', 0, readSync(file, bytes, 0, bytes.length, 0));
  } catch (error) {
    if (error.code === 'ENOENT') return [];
    return [{ at: null, host: 'unreadable', port: null }];
  } finally { if (file !== undefined) closeSync(file); }
  return text.split('\n').filter(line => line.trim()).map(line => {
    try {
      const { at, host, port } = JSON.parse(line);
      if (typeof host === 'string') return { at: String(at).slice(0, 40), host: host.slice(0, 255), port: Number(port) || null };
    } catch { /* not a record */ }
    return { at: null, host: 'unreadable', port: null };
  });
}

/** Throws unless this user may start this Node as `user`, an ordinary user other than this one. */
function assertTargetUser(user) {
  if (!/^[a-z_][a-z0-9_-]{0,31}$/.test(user)) throw new Error(`"${user}" is not a plain user name`);
  const probe = spawnSync('sudo', [...asUser(user), process.execPath, '-p', '`${process.version} ${process.geteuid()}`'], { cwd: '/', encoding: 'utf8', timeout: 15_000 });
  const [version, uid] = (probe.stdout ?? '').trim().split(' ');
  if (probe.status !== 0 || version !== process.version || !/^\d+$/.test(uid)) {
    throw new Error(`Cannot run ${process.execPath} as ${user}, so the host is not started: ${(probe.error?.message ?? probe.stderr).trim() || `exit ${probe.status}`}`);
  }
  if (Number(uid) === 0 || Number(uid) === process.geteuid()) {
    throw new Error(`${user} is ${Number(uid) === 0 ? 'root' : 'the user running this'}: give another ordinary user`);
  }
}

export async function startStack({ appRoot, repoRoot = appRoot, targetUser = null }) {
  if (targetUser !== null) assertTargetUser(targetUser);
  // Read (and hash-check) the mirrored files first: a failure here starts nothing.
  const mirror = siteMirror(repoRoot);
  const manifest = join(appRoot, 'frontend/dist/client/.vite/manifest.json');
  if (!existsSync(manifest)) throw new Error(`No client build at ${appRoot}; run npm run app:build there first`);
  const cityCatalog = JSON.parse(readFileSync(join(repoRoot, 'go-api/city_catalog.json'), 'utf8'));
  const api = createServer(apiHandler(cityCatalog));
  const apiUrl = await listen(api);
  const port = await freePort();
  const scratch = mkdtempSync(join(tmpdir(), 'moso-perf-'));
  // The host reads every API from the fixture API. Each URL is checked here, and
  // the host is started with loopback-only.mjs, which refuses any connection
  // that is not to a loopback address: a host that would fall back to the
  // production API (frontend/server.mjs does when PUBLIC_API_BASE is unset)
  // fails closed, and its refused connections void the run.
  const upstreams = { PUBLIC_API_BASE: `${apiUrl}/api`, PUBLIC_API_LOCAL: `${apiUrl}/api`, SESSION_URL: `${apiUrl}/api/session` };
  assertLoopbackUrls(upstreams);
  const refusedLog = join(scratch, 'refused-connections.ndjson');
  const env = {
    PATH: process.env.PATH, APP_PORT: String(port), APP_ADDR: '127.0.0.1',
    APP_ORIGIN: 'https://mielenosoitukset.fi', ...upstreams, STATIC_DIR: join(appRoot, 'mielenosoitukset_fi/static'),
    PUBLIC_LOCKDOWN_OVERRIDE_FILE: join(scratch, 'no-override'), TZ: 'Europe/Helsinki',
    PERF_REFUSED_CONNECTIONS_LOG: refusedLog,
  };
  const server = join(appRoot, 'frontend/server.mjs');
  let child;
  if (targetUser === null) {
    const guard = pathToFileURL(join(fixtures, 'loopback-only.mjs')).href;
    child = spawn(process.execPath, ['--import', guard, server], { env, stdio: ['ignore', 'pipe', 'pipe'] });
  } else {
    // The other user may not be able to read this checkout, so it gets copies
    // it can read but not change, and a log it can only append to or empty
    // (the directory stays this user's). Modes are set whatever the umask is.
    for (const name of ['loopback-only.mjs', 'loopback.mjs', 'host-supervisor.mjs']) {
      copyFileSync(join(fixtures, name), join(scratch, name));
      chmodSync(join(scratch, name), 0o644);
    }
    writeFileSync(refusedLog, '');
    chmodSync(refusedLog, 0o666);
    chmodSync(scratch, 0o755);
    // This user may not signal the other user's processes, so the supervisor
    // stops the host when its stdin closes, which also happens if the harness dies.
    child = spawn('sudo', [...asUser(targetUser, env), process.execPath, join(scratch, 'host-supervisor.mjs'),
      pathToFileURL(join(scratch, 'loopback-only.mjs')).href, server], { cwd: '/', stdio: ['pipe', 'pipe', 'pipe'] });
    child.stdin.on('error', () => { /* it has ended */ });
  }
  /** Connections the host tried to open to other than loopback addresses, oldest first. */
  const refusedConnections = () => readRefusedLog(refusedLog);
  let output = '';
  child.stdout.on('data', chunk => { output += chunk; });
  child.stderr.on('data', chunk => { output += chunk; });
  const baseUrl = `http://127.0.0.1:${port}`;
  let proxy = null;
  let mirrorServer = null;
  // Missing paths come from requests, so they are counted in a Map, never as object keys.
  const mirrorLog = { served: 0, missing: new Map() };
  let mirrorBase = null;
  const running = () => child.exitCode === null && child.signalCode === null;
  // If the harness exits without calling stop (process.exit, an uncaught
  // error), the host must not outlive it. An exit handler cannot wait, so it kills.
  // A host under another user is stopped by its supervisor, as its stdin closes.
  const orphanGuard = () => { if (running() && targetUser === null) child.kill('SIGKILL'); };
  process.once('exit', orphanGuard);
  // Only the processes and servers started here are stopped, by handle, never by pattern.
  const stop = async () => {
    process.off('exit', orphanGuard);
    if (running() && targetUser !== null) {
      // The supervisor gives the host 5 s, then kills its process group.
      const exited = new Promise(resolve => child.once('exit', () => resolve('exited')));
      child.stdin.end();
      if (await Promise.race([exited, new Promise(resolve => setTimeout(resolve, 15_000, 'timeout'))]) === 'timeout') {
        process.stderr.write(`moso-perf: the host running as ${targetUser} did not stop within 15 s\n`);
        child.unref();
        for (const stream of child.stdio) stream?.destroy();
      }
    } else if (running()) {
      // The host's graceful close waits for open connections; give it 5 s, then kill it.
      const exited = new Promise(resolve => child.once('exit', () => resolve('exited')));
      child.kill('SIGTERM');
      if (await Promise.race([exited, new Promise(resolve => setTimeout(resolve, 5000, 'timeout'))]) === 'timeout') {
        child.kill('SIGKILL');
        await exited;
      }
    }
    for (const server of [proxy, mirrorServer].filter(Boolean)) {
      server.closeAllConnections?.();
      await new Promise(resolve => server.close(resolve));
    }
    api.closeAllConnections?.();
    await new Promise(resolve => api.close(resolve));
    rmSync(scratch, { recursive: true, force: true });
  };
  const deadline = Date.now() + 20_000;
  try {
    for (;;) {
      if (child.exitCode !== null) throw new Error(`React host exited: ${output}`);
      try {
        if ((await fetch(`${baseUrl}/health`)).ok) break;
      } catch { /* not listening yet */ }
      if (Date.now() > deadline) throw new Error(`React host did not start: ${output}`);
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    // Production compresses text with gzip at the web server and edge; the Node
    // host does not. Timing runs use this proxy so throttled transfers match.
    const accepts = incoming => /\bgzip\b/.test(incoming.headers['accept-encoding'] ?? '');
    // cdn2's headers as they are in production: cached for 31 days, CORS open
    // (the page loads the files with crossorigin), no Timing-Allow-Origin.
    const compressed = new Map();
    mirrorServer = createServer((incoming, outgoing) => {
      outgoing.on('error', () => {});
      const original = mirroredUrl(incoming.url);
      const file = original && mirror.lookup(original);
      if (!file) {
        const key = (original ?? incoming.url).split('?')[0];
        mirrorLog.missing.set(key, (mirrorLog.missing.get(key) ?? 0) + 1);
        outgoing.writeHead(404, { 'content-type': 'text/plain', 'access-control-allow-origin': '*' });
        outgoing.end('not mirrored');
        return;
      }
      mirrorLog.served++;
      const headers = { 'content-type': file.contentType, 'cache-control': 'public, max-age=2678400',
        'access-control-allow-origin': '*', vary: 'Accept-Encoding' };
      let body = file.body;
      if (accepts(incoming)) {
        if (!compressed.has(file)) compressed.set(file, gzipSync(file.body, { level: 6 }));
        body = compressed.get(file);
        headers['content-encoding'] = 'gzip';
      }
      outgoing.writeHead(200, { ...headers, 'content-length': String(body.length) });
      outgoing.end(incoming.method === 'HEAD' ? undefined : body);
    });
    mirrorBase = await listen(mirrorServer);
    proxy = createServer((incoming, outgoing) => {
      // A reset mid-stream ends this one response, never the run.
      const fail = () => { if (outgoing.headersSent) outgoing.destroy(); else { outgoing.writeHead(502); outgoing.end(); } };
      outgoing.on('error', () => {});
      const upstream = request({ host: '127.0.0.1', port, path: incoming.url, method: incoming.method,
        headers: { ...incoming.headers, 'accept-encoding': 'identity' } }, response => {
        response.on('error', fail);
        const headers = { ...response.headers };
        const compressible = /text\/|javascript|json|svg|xml/.test(headers['content-type'] ?? '');
        if (compressible && response.statusCode === 200 && incoming.method !== 'HEAD' && !headers['content-encoding']) {
          // Text is rewritten to the mirror as it streams; its length changes, so it is sent chunked.
          delete headers['content-length'];
          const rewriter = siteUrlRewriter(mirrorBase);
          rewriter.on('error', fail);
          let body = response.pipe(rewriter);
          if (accepts(incoming)) {
            headers['content-encoding'] = 'gzip';
            headers.vary = headers.vary ? `${headers.vary}, Accept-Encoding` : 'Accept-Encoding';
            const gzip = createGzip({ level: 6 });
            gzip.on('error', fail);
            body = body.pipe(gzip);
          }
          outgoing.writeHead(response.statusCode, headers);
          body.pipe(outgoing);
        } else {
          outgoing.writeHead(response.statusCode, headers);
          response.pipe(outgoing);
        }
      });
      upstream.on('error', fail);
      incoming.on('error', () => upstream.destroy());
      incoming.pipe(upstream);
    });
    const compressedUrl = await listen(proxy);
    return { baseUrl, compressedUrl, mirrorUrl: mirrorBase, apiUrl: `${apiUrl}/api`,
      // Under another user the child here is sudo, not the host.
      pid: targetUser === null ? child.pid : null, output: () => output,
      mirrorLog: () => ({ served: mirrorLog.served, missing: Object.fromEntries(mirrorLog.missing) }), refusedConnections, stop };
  } catch (error) {
    await stop();
    throw error;
  }
}
