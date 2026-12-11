// A local public stack for deterministic checks: the real React host
// (frontend/server.mjs, after `npm run app:build`) in front of a fake public API
// and session endpoint. No database or credentials. The server render and the
// browser both read the fixture API (PUBLIC_API_LOCAL and PUBLIC_API_BASE), so
// no request reaches the production API; the pages still reference their
// third-party fonts and the cdn2 stylesheet, as production does.
//
// The fixture data is synthetic. Event titles carry FIXTURE_MARK so a check can
// tell server-rendered event text from shell copy.
import { createServer } from 'node:http';
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

export const FIXTURE_MARK = 'Velocity-testitapahtuma';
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
export async function startStack({ appRoot, repoRoot = appRoot }) {
  const manifest = join(appRoot, 'frontend/dist/client/.vite/manifest.json');
  if (!existsSync(manifest)) throw new Error(`No client build at ${appRoot}; run npm run app:build there first`);
  const cityCatalog = JSON.parse(readFileSync(join(repoRoot, 'go-api/city_catalog.json'), 'utf8'));
  const api = createServer(apiHandler(cityCatalog));
  const apiUrl = await listen(api);
  const port = await freePort();
  const scratch = mkdtempSync(join(tmpdir(), 'moso-perf-'));
  const child = spawn(process.execPath, [join(appRoot, 'frontend/server.mjs')], {
    env: {
      PATH: process.env.PATH, APP_PORT: String(port), APP_ADDR: '127.0.0.1',
      APP_ORIGIN: 'https://mielenosoitukset.fi',
      PUBLIC_API_BASE: `${apiUrl}/api`, PUBLIC_API_LOCAL: `${apiUrl}/api`,
      SESSION_URL: `${apiUrl}/api/session`, STATIC_DIR: join(appRoot, 'mielenosoitukset_fi/static'),
      PUBLIC_LOCKDOWN_OVERRIDE_FILE: join(scratch, 'no-override'), TZ: 'Europe/Helsinki',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let output = '';
  child.stdout.on('data', chunk => { output += chunk; });
  child.stderr.on('data', chunk => { output += chunk; });
  const baseUrl = `http://127.0.0.1:${port}`;
  const running = () => child.exitCode === null && child.signalCode === null;
  // If the harness exits without calling stop (process.exit, an uncaught
  // error), the host must not outlive it. An exit handler cannot wait, so it kills.
  const orphanGuard = () => { if (running()) child.kill('SIGKILL'); };
  process.once('exit', orphanGuard);
  // Only the processes and servers started here are stopped, by handle, never by pattern.
  const stop = async () => {
    process.off('exit', orphanGuard);
    if (running()) {
      // The host's graceful close waits for open requests; give it 5 s, then kill it.
      const exited = new Promise(resolve => child.once('exit', () => resolve('exited')));
      child.kill('SIGTERM');
      if (await Promise.race([exited, new Promise(resolve => setTimeout(resolve, 5000, 'timeout'))]) === 'timeout') {
        child.kill('SIGKILL');
        await exited;
      }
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
  } catch (error) {
    await stop();
    throw error;
  }
  return { baseUrl, apiUrl: `${apiUrl}/api`, pid: child.pid, output: () => output, stop };
}
