// Public app host: server-owned document metadata and the React client bundle.
//
// Most public pages, event pages included, carry server-rendered React markup
// that the client hydrates; see docs/react-ssr-app.md for the rendering split.
import { createServer } from 'node:http';
import { isIP } from 'node:net';
import { readFileSync, existsSync } from 'node:fs';
import { readFile, realpath, stat } from 'node:fs/promises';
import { extname, join, normalize, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { availabilityReader } from './public-availability.mjs';
import { createTiming, timedFetch, timingStore } from './server-timing.mjs';

const root = resolve(fileURLToPath(new URL('.', import.meta.url)));
const clientDir = join(root, 'dist', 'client');
const manifestPath = join(clientDir, '.vite', 'manifest.json');

const port = Number(process.env.APP_PORT || 8090);
const origin = (process.env.APP_ORIGIN || `http://127.0.0.1:${port}`).replace(/\/+$/, '');
// The API address has no default. A default to production once sent every local
// and test host's reads to the live API, so a host started without it refuses
// to start. Production sets it in deploy/public-app/environment.
const apiBaseSetting = (process.env.PUBLIC_API_BASE || '').trim();
if (!apiBaseSetting) {
  console.error('PUBLIC_API_BASE is not set. Set it to the public API address the browser uses, '
    + 'for example a local fixture API for tests and labs. The host has no default.');
  process.exit(1);
}
const apiBase = apiBaseSetting.replace(/\/+$/, '');
// Server-side reads prefer a local API address, so the host does not pay a
// public round trip to itself. Browsers keep using PUBLIC_API_BASE.
const apiReadBase = (process.env.PUBLIC_API_LOCAL || apiBase).replace(/\/+$/, '');
// Reads made while a request is served are timed for its Server-Timing header.
const timings = timingStore();
globalThis.fetch = timedFetch(globalThis.fetch, timings, apiReadBase);
const publicAvailable = availabilityReader(apiReadBase);
// Served during a lockdown: god sign-in, the status page and the campaign the
// maintenance page links to.
const lockdownExempt = (path) => ['/auth/god', '/status', '/kampanja/'].includes(path)
  || path.startsWith('/kampanja/confirm/');
const flaskOrigin = (process.env.FLASK_API_ORIGIN || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const sessionUrl = process.env.SESSION_URL || `${flaskOrigin}/api/session`;
const flaskSocketPath = process.env.FLASK_SOCKET_PATH || undefined;
// Local verification only: production serves /static directly from the web server.
const staticDir = process.env.STATIC_DIR ? resolve(process.env.STATIC_DIR) : null;

if (!existsSync(manifestPath)) {
  console.error(`Missing client build manifest at ${manifestPath}. Run the app build first.`);
  process.exit(1);
}

function assetTags(manifest) {
  const entry = manifest['src/app/client.tsx'];
  if (!entry) throw new Error('Client entry is missing from the manifest');
  const css = new Set(entry.css ?? []);
  const modules = new Set([entry.file]);
  for (const name of entry.imports ?? []) {
    const imported = manifest[name];
    if (!imported) continue;
    modules.add(imported.file);
    for (const file of imported.css ?? []) css.add(file);
  }
  function routeAssets(name) {
    const files = new Set();
    const styles = new Set();
    const visited = new Set();
    function collect(key) {
      if (visited.has(key) || !manifest[key]) return;
      visited.add(key);
      const chunk = manifest[key];
      files.add(chunk.file);
      for (const file of chunk.css ?? []) styles.add(file);
      for (const dependency of chunk.imports ?? []) collect(dependency);
    }
    collect(name);
    return [...files].filter(file => file.endsWith('.js'))
      .map(file => `<link rel="modulepreload" href="/app-assets/${file}">`).join('')
      + [...styles].map(file => `<link rel="stylesheet" href="/app-assets/${file}">`).join('');
  }
  return {
    home: routeAssets('src/pages/HomePage.tsx'),
    detail: routeAssets('src/app/DetailRoute.tsx'),
    listing: routeAssets('src/app/ListingScreen.tsx'),
    organization: routeAssets('src/app/OrganizationScreen.tsx'),
    cities: routeAssets('src/pages/CitiesPage.tsx'),
    today: routeAssets('src/app/TodayScreen.tsx'),
    submit: routeAssets('src/app/SubmitScreen.tsx'),
    calendar: routeAssets('src/app/CalendarScreen.tsx'),
    calendarYear: routeAssets('src/app/YearCalendarScreen.tsx'),
    godAuth: routeAssets('src/app/GodScreen.tsx'),
    pride: routeAssets('src/app/PrideScreen.tsx'),
    information: routeAssets('src/app/InformationScreen.tsx'),
    campaign: routeAssets('src/app/CampaignScreen.tsx'),
    fundraising: routeAssets('src/app/FundraisingScreen.tsx'),
    contact: routeAssets('src/app/ContactScreen.tsx'),
    follow: routeAssets('src/app/FollowScreen.tsx'),
    cityAdmin: routeAssets('src/app/CityAdminApplyScreen.tsx'),
    orgRequest: routeAssets('src/app/OrgRequestScreen.tsx'),
    orgRequestStatus: routeAssets('src/app/OrgRequestStatusScreen.tsx'),
    orgRecovery: routeAssets('src/app/OrgRecoveryScreen.tsx'),
    organizationFill: routeAssets('src/app/OrganizationFillScreen.tsx'),
    suggestChange: routeAssets('src/app/SuggestChangeScreen.tsx'),
    status: routeAssets('src/app/StatusScreen.tsx'),
    cancelLink: routeAssets('src/app/CancelLinkScreen.tsx'),
    volunteerConfirm: routeAssets('src/app/VolunteerConfirmScreen.tsx'),
    emailConfirm: routeAssets('src/app/EmailConfirmScreen.tsx'),
    orgInvite: routeAssets('src/app/OrgInviteScreen.tsx'),
    developer: routeAssets('src/app/DeveloperScreen.tsx'),
    profile: routeAssets('src/app/ProfileScreen.tsx'),
    accountSettings: routeAssets('src/app/AccountSettingsScreen.tsx'),
    notifications: routeAssets('src/app/NotificationsScreen.tsx'),
    passwordResetRequest: routeAssets('src/app/PasswordResetRequestScreen.tsx'),
    login: routeAssets('src/app/LoginScreen.tsx'),
    register: routeAssets('src/app/RegisterScreen.tsx'),
    passwordReset: routeAssets('src/app/PasswordResetScreen.tsx'),
    caseAnswer: routeAssets('src/app/CaseAnswerScreen.tsx'),
    forcedPassword: routeAssets('src/app/ForcedPasswordScreen.tsx'),
    forcedIdentity: routeAssets('src/app/ForcedIdentityScreen.tsx'),
    registerNextSteps: routeAssets('src/app/RegisterNextStepsScreen.tsx'),
    logout: routeAssets('src/app/LogoutScreen.tsx'),
    head: [...css].map((file) => `<link rel="stylesheet" href="/app-assets/${file}">`)
      .concat([...modules].filter((file) => file.endsWith('.js'))
        .map((file) => `<link rel="modulepreload" href="/app-assets/${file}">`)).join('\n'),
    scripts: `<script type="module" src="/app-assets/${entry.file}"></script>`,
  };
}

const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
const assets = assetTags(manifest);
const { renderPage, edgeHeaders, sessionCookieHeader, clearServerCaches } = await import(new URL('./dist/server/render.js', import.meta.url));
// Edge caching of anonymous public pages: off unless EDGE_HTML_CACHE=on, and
// effective only with the reviewed Cloudflare rule (docs/performance/velocity/html-edge-cache.md).
const edgeEnabled = process.env.EDGE_HTML_CACHE === 'on';
const edgeTtlSetting = process.env.EDGE_HTML_TTL;

const types = {
  '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8', '.svg': 'image/svg+xml',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.woff2': 'font/woff2', '.map': 'application/json',
};

// Every page is tagged, also one the host does not mark as cacheable: a tag
// never makes a response cacheable, and a page that some cache rule stores
// anyway, under any address or query, is then emptied by the same tag purges
// as the marked pages (go-api/edge_purge.go). Cloudflare removes the header.
const pageTags = 'html,html-events';

function sendHTML(response, status, html, headOnly, extraHeaders = {}) {
  response.writeHead(status, {
    'Content-Type': 'text/html; charset=utf-8',
    // The header depends on the session cookie; never share it through a cache.
    'Cache-Control': 'no-store',
    Vary: 'Cookie',
    'Cache-Tag': pageTags,
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    ...extraHeaders,
  });
  response.end(headOnly ? undefined : html);
}

async function serveAsset(pathname, response, headOnly, prefix = '/app-assets/', directory = clientDir) {
  try {
    const relative = normalize(decodeURIComponent(pathname.slice(prefix.length)));
    const base = await realpath(directory);
    const file = await realpath(resolve(directory, relative));
    if (!file.startsWith(`${base}/`) || !(await stat(file)).isFile()) throw new Error('Not an asset');
    const body = headOnly ? undefined : await readFile(file);
    response.writeHead(200, {
      'Content-Type': types[extname(file)] || 'application/octet-stream',
      // Only the app bundle has hashed file names; existing site assets keep a short cache.
      'Cache-Control': prefix === '/app-assets/'
        ? 'public, max-age=31536000, immutable' : 'public, max-age=3600',
      'X-Content-Type-Options': 'nosniff',
    });
    response.end(body);
  } catch {
    response.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
    response.end(headOnly ? undefined : 'not found');
  }
}

const server = createServer((request, response) => {
  const timing = createTiming();
  return timings.run(timing, () => handle(request, response, timing));
});

async function handle(request, response, timing) {
  const headOnly = request.method === 'HEAD';
  let url;
  try { url = new URL(request.url ?? '/', 'http://localhost'); }
  catch {
    response.writeHead(400, { 'Content-Type': 'text/plain; charset=utf-8' });
    response.end(headOnly ? undefined : 'invalid request URL');
    return;
  }
  if (url.pathname === '/internal/cache/clear') {
    clearCaches(request, response);
    return;
  }
  if (request.method !== 'GET' && !headOnly) {
    response.writeHead(405, { Allow: 'GET, HEAD', 'Content-Type': 'text/plain; charset=utf-8' });
    response.end('method not allowed');
    return;
  }
  if (url.pathname === '/health') {
    response.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
    response.end(headOnly ? undefined : JSON.stringify({ status: 'ok', build_sha: process.env.APP_BUILD_SHA || 'development' }));
    return;
  }
  if (url.pathname.startsWith('/app-assets/')) {
    await serveAsset(url.pathname, response, headOnly);
    return;
  }
  if (staticDir && url.pathname.startsWith('/static/')) {
    await serveAsset(url.pathname, response, headOnly, '/static/', staticDir);
    return;
  }
  try {
    // Only our loopback reverse proxy may supply a forwarded client address.
    // Apache appends its peer on the right, matching Flask's one-hop ProxyFix.
    const peer = request.socket.remoteAddress;
    const localProxy = peer === '127.0.0.1' || peer === '::1' || peer === '::ffff:127.0.0.1';
    const forwarded = request.headers['x-forwarded-for'];
    const candidate = localProxy && typeof forwarded === 'string'
      ? forwarded.split(',').at(-1)?.trim() : peer;
    const clientIp = candidate && isIP(candidate) ? candidate : undefined;
    const cfCandidate = request.headers['cf-connecting-ipv6'] ?? request.headers['cf-connecting-ip'];
    const cloudflareIp = localProxy && typeof cfCandidate === 'string' && isIP(cfCandidate)
      ? cfCandidate : undefined;
    const publicUnavailable = lockdownExempt(url.pathname) ? false : !await publicAvailable();
    const renderStarted = timing.now();
    const result = await renderPage({
      path: url.pathname, search: url.search, origin, apiBase, apiReadBase, sessionUrl, flaskSocketPath,
      cookie: request.headers.cookie,
      headOnly,
      clientIp,
      cloudflareIp,
      doNotTrack: request.headers.dnt === '1',
      publicUnavailable,
      timing: (name, milliseconds, description) => timing.add(name, milliseconds, description),
    }, assets);
    timing.finishRender(renderStarted);
    if (result.redirect) {
      // A site-relative preview target stays on the same public origin; the web
      // server decides which handler owns the flagged request.
      // Route headers such as the campaign gate's noindex still apply; caching stays off.
      response.writeHead(result.status, {
        ...(result.headers ?? {}),
        Location: result.redirect, 'Content-Length': '0', 'Cache-Control': 'no-store', Vary: 'Cookie',
        'Server-Timing': timing.header(),
      });
      response.end();
      return;
    }
    const edge = edgeHeaders({ enabled: edgeEnabled, method: request.method, candidate: result.edge, status: result.status,
      sessionCookie: Boolean(sessionCookieHeader(request.headers.cookie)), doNotTrack: request.headers.dnt === '1',
      publicUnavailable, responseHeaders: result.headers, ttlSetting: edgeTtlSetting });
    sendHTML(response, result.status, result.html, headOnly, { ...result.headers, ...edge, 'Server-Timing': timing.header() });
  } catch (error) {
    console.error('Page rendering failed', error);
    sendHTML(response, 503, '<!DOCTYPE html><html lang="fi"><meta name="viewport" content="width=device-width, initial-scale=1">'
      + '<title>Palvelu ei ole juuri nyt käytettävissä</title>'
      + '<style>body{margin:0;font:1rem/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f5f7fb;color:#1a2233}main{max-width:36rem;margin:12vh auto 0;padding:0 1.25rem}h1{font-size:1.6rem;line-height:1.25;margin:0 0 1rem}p{margin:0 0 1rem}a{color:#0a3a9f;font-weight:600}a:focus-visible{outline:3px solid #0a3a9f;outline-offset:3px}@media (prefers-color-scheme:dark){body{background:#12151c;color:#e8ecf4}a{color:#9db8ff}a:focus-visible{outline-color:#9db8ff}}</style>'
      + '<main><h1>Palvelu ei ole juuri nyt käytettävissä</h1>'
      + '<p>Yritä hetken kuluttua uudelleen.</p></main>', headOnly, { 'Server-Timing': timing.header() });
  }
}

// The Go API empties these in-process caches before it purges edge copies, so a
// refill is never rendered from an older copy. Only a direct loopback call may
// do it: anything that came through the web server carries forwarding headers
// and gets the same 404 as an unknown path.
function clearCaches(request, response) {
  const peer = request.socket.remoteAddress;
  const loopback = peer === '127.0.0.1' || peer === '::1' || peer === '::ffff:127.0.0.1';
  const forwarded = ['x-forwarded-for', 'x-forwarded-host', 'forwarded', 'cf-connecting-ip', 'x-real-ip']
    .some((name) => request.headers[name] !== undefined);
  if (!loopback || forwarded || request.method !== 'POST') {
    response.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' });
    response.end('not found');
    return;
  }
  const cleared = clearServerCaches();
  response.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  response.end(JSON.stringify({ status: 'success', cleared }));
}

server.listen(port, process.env.APP_ADDR || '127.0.0.1', () => {
  console.log(`Public app listening on ${process.env.APP_ADDR || '127.0.0.1'}:${port} for ${origin}`);
});

function stop() {
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(1), 10_000).unref();
}
process.on('SIGTERM', stop);
process.on('SIGINT', stop);
