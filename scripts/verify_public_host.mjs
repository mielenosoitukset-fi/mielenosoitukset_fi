import assert from 'node:assert/strict';
import { createServer, request } from 'node:http';
import { spawn } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

// Run after npm run app:build. No MongoDB, credentials or external services required.
const root = fileURLToPath(new URL('..', import.meta.url)).replace(/\/$/, '');
const cityCatalog = JSON.parse(readFileSync(`${root}/go-api/city_catalog.json`, 'utf8'));
const { renderPage, edgeHeaders, clearServerCaches } = await import(pathToFileURL(`${root}/frontend/dist/server/render.js`));
let reads = 0;
const sessionServer = createServer((req, res) => {
  reads++;
  if (req.url === '/down') { res.writeHead(503); res.end(); return; }
  const name = req.headers.cookie?.includes('alice') ? 'Alice' : 'Bob';
  const authenticated = Boolean(req.headers.cookie);
  setTimeout(() => {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ authenticated, name, locale: 'fi', locales: [{ code: 'fi', name: 'Suomi' }],
      role: authenticated ? 'user' : 'guest', site_analytics_enabled: true, matomo_enabled: true,
      ...(authenticated ? { logout_token: 'x'.repeat(30) + '.' + 'y'.repeat(20) } : {}) }));
  }, 25);
});
await new Promise(resolve => sessionServer.listen(0, '127.0.0.1', resolve));
const base = `http://127.0.0.1:${sessionServer.address().port}`;
// The home batch is read by the server, so it needs its own address; the session
// fake below is only a session endpoint.
const homeApi = createServer((req, res) => {
  res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify({ events: [], recommended: false }));
});
await new Promise(resolve => homeApi.listen(0, '127.0.0.1', resolve));
const homeBase = `http://127.0.0.1:${homeApi.address().port}/api`;
const input = { path: '/', origin: 'https://example.test', apiBase: `${base}/api`,
  apiReadBase: homeBase, sessionUrl: `${base}/session` };
const assets = { head: '', scripts: '' };
const page = (changes = {}) => renderPage({ ...input, ...changes }, assets);
const bootstrap = html => JSON.parse(html.match(/id="app-bootstrap">([\s\S]*?)<\/script>/)[1]);
// Drops each <tag …>…</tag> element by string search, not a regular expression, so
// a check of server-rendered markup never counts text that is only inside a script
// or noscript. An element left open drops the rest of the page.
const withoutElements = (html, tags) => {
  let text = html;
  for (let previous; previous !== text;) {
    previous = text;
    for (const tag of tags) {
      let kept = '';
      let from = 0;
      for (let start = text.indexOf(`<${tag}`); start >= 0; start = text.indexOf(`<${tag}`, from)) {
        kept += text.slice(from, start);
        const close = text.indexOf(`</${tag}`, start);
        from = close < 0 ? text.length : (text.indexOf('>', close) + 1 || text.length);
      }
      text = kept + text.slice(from);
    }
  }
  return text;
};
assert.equal(withoutElements('a<script>b</script >c<noscript>d</noscript>e<scr<script></script>ipt>f</script>g<script>h',
  ['script', 'noscript']), 'aceg');
try {
  assert.equal((await page({ path: '/not-migrated' })).status, 404);
  assert.equal(reads, 0, 'Unknown routes must not fetch a session');
  const anonymous = await Promise.all(Array.from({ length: 8 }, () => page()));
  assert.equal(reads, 1, 'Concurrent cookieless requests share one public configuration read');
  assert(anonymous.every(result => !bootstrap(result.html).session.authenticated));
  assert(anonymous.every(result => bootstrap(result.html).session.name === null));
  await page();
  assert.equal(reads, 1, 'Warm public configuration avoids another request');
  const dnt = await page({ doNotTrack: true });
  assert.equal(bootstrap(dnt.html).session.siteAnalyticsEnabled, false);
  assert.equal(bootstrap(dnt.html).session.matomoEnabled, false);
  assert(!dnt.html.includes('web-vitals.iife.js'));
  assert.equal(bootstrap((await page()).html).session.siteAnalyticsEnabled, true,
    'DNT must not mutate the shared public configuration');
  // Only Flask's session cookie can change the answer: analytics, Cloudflare and
  // layout cookies, or a cleared session cookie, read the shared summary.
  for (const cookie of ['_pk_id.1.abc=1; cf_clearance=x', 'detail_layout=classic', 'session=', 'sessionid=1; xsession=2']) {
    const timed = [];
    const other = await page({ cookie, timing: (name, ms, description) => timed.push([name, description]) });
    assert.equal(reads, 1, `A request with only "${cookie}" must not read the session from Flask`);
    assert.equal(bootstrap(other.html).session.authenticated, false);
    assert.equal(bootstrap(other.html).session.unverified, undefined, 'A non-session cookie is anonymous, not unverified');
    assert.deepEqual(timed, [['session', 'shared']]);
  }
  const timedSignedIn = [];
  await page({ cookie: '_pk_id=1; session=alice', timing: (name, ms, description) => timedSignedIn.push([name, description, ms >= 0]) });
  assert.equal(reads, 2, 'A session cookie among other cookies reads the session');
  assert.deepEqual(timedSignedIn, [['session', 'private', true]]);
  reads = 1;
  const [alice, bob] = await Promise.all([page({ cookie: 'session=alice' }), page({ cookie: 'session=bob' })]);
  assert.equal(reads, 3, 'Cookie-bearing requests must not share reads');
  assert.equal(bootstrap(alice.html).session.name, 'Alice');
  assert.equal(bootstrap(bob.html).session.name, 'Bob');
  // Signing out is a POST form in the header menu and footer, never a followable link.
  const readsBefore = reads;
  const signedInPage = (await page({ path: '/info', cookie: 'session=alice' })).html;
  assert(!signedInPage.includes('href="/users/auth/logout"'), 'a signed-in page must not link to a GET sign-out');
  assert((signedInPage.match(/<form [^>]*action="\/users\/auth\/logout"[^>]*method="post"/g) ?? []).length >= 2, 'header menu and footer post the sign-out form');
  assert(signedInPage.includes('name="logout_token"'));
  assert(!(await page({ path: '/info' })).html.includes('name="logout_token"'), 'anonymous pages carry no sign-out token');
  reads = readsBefore;
  assert.equal(bootstrap((await page()).html).session.name, null);
  const forms = await Promise.all(Array.from({ length: 8 }, () => page({ path: '/submit' })));
  const tokens = forms.map(result => bootstrap(result.html).submission.token);
  assert.equal(new Set(tokens).size, 8, 'Submission idempotency tokens are per document, never shared');
  for (const result of forms) {
    assert.equal(result.status, 200);
    assert.equal(result.headers['Cache-Control'], 'no-store');
    assert.match(result.html, /<title>Ilmoita mielenosoituksesta \| Mielenosoitukset.fi<\/title>/);
    assert.match(result.html, /<link rel="canonical" href="https:\/\/example.test\/submit">/);
    assert.match(result.html, /<noscript><article class="submit-page">/);
    assert.match(result.html, /name="submission_token"/);
    assert(!bootstrap(result.html).submission.canEditDemo);
  }
  assert.equal((await page({ path: '/submit/facebook_import' })).status, 404,
    'Nested import POST handling remains outside the page host');
  console.log('PASS: standalone submission head/no-JS form and per-document tokens without content reads');
  const originalNow = Date.now;
  try {
    for (const elapsed of [31_000, 299_000]) {
      Date.now = () => originalNow() + elapsed;
      await page();
      assert.equal(reads, 3, 'Public configuration stays cached before five minutes');
    }
    Date.now = () => originalNow() + 301_000;
    await page();
  } finally { Date.now = originalNow; }
  assert.equal(reads, 4, 'Expired public configuration is refreshed');
  await page({ sessionUrl: `${base}/down` });
  await page({ sessionUrl: `${base}/down` });
  assert.equal(reads, 6, 'Failed configuration reads must not be cached');
  // A cookie whose session read fails is unknown, never a guest; without a cookie it is simply anonymous.
  assert.equal(bootstrap((await page({ sessionUrl: `${base}/down`, cookie: 'session=alice' })).html).session.unverified, true);
  assert.equal(bootstrap((await page({ sessionUrl: `${base}/down` })).html).session.unverified, undefined);
  assert.equal(bootstrap((await page({ cookie: 'session=alice' })).html).session.unverified, undefined);
  console.log('PASS: unknown-route zero reads; eight concurrent anonymous pages one read; warm zero reads; private sessions isolated; TTL and failure handling');
  for (const [path, heading, canonical, anchor] of [
    ['/info', 'Tietoa Mielenosoitukset.fi', '/info'],
    ['/ohjeet', 'Selkeät ohjeet kaikille järjestäjille', '/ohjeet', 'submit-checklist'],
    ['/ohjeet/', 'Selkeät ohjeet kaikille järjestäjille', '/ohjeet', 'faq'],
    ['/privacy', 'Tietosuojaseloste', '/privacy'],
    ['/terms', 'Käyttöehdot', '/terms', 'terms-appeal'],
    ['/upcoming/translations/', 'Käännöshanke', '/upcoming/translations/'],
  ]) {
    const response = await page({ path });
    assert.equal(response.status, 200, path);
    const body = response.html.split('<body>')[1].split('<script type="application/json"')[0];
    assert(body.includes(heading) && body.includes('id="main-content"'), path);
    assert(response.html.includes(`rel="canonical" href="${input.origin}${canonical}"`), path);
    if (anchor) assert(body.includes(`id="${anchor}"`), path);
  }
  assert.equal((await page({ path: '/upcoming/translations/join' })).status, 404);
  const infoBody = result => result.html.split('<body>')[1].split('<script type="application/json"')[0];
  assert(!infoBody(await page({ path: '/info' })).includes('about-campaign'), 'Anonymous visitors do not see a campaign that sends them to login');
  assert(infoBody(await page({ path: '/info', cookie: 'session=alice' })).includes('about-campaign'), 'Signed-in visitors can preview the campaign');
  assert(infoBody(await page({ path: '/info' })).includes('about-facts'));
  console.log('PASS: information pages render readable HTML and retain canonical URLs and anchors');
  const apiDocs = await page({ path: '/api-docs/', search: '?lang=fi&source=test' });
  assert.equal(apiDocs.status, 200);
  assert(apiDocs.html.includes('<title>API-dokumentaatio | Mielenosoitukset.fi</title>'));
  assert(apiDocs.html.includes('name="description" content="Mielenosoitukset.fi - Tietoa mielenosoituksista ja aktivismista Suomessa."'));
  assert(!apiDocs.html.includes('rel="canonical"'), 'Preserve the empty Flask canonical block');
  const apiDocsBody = infoBody(apiDocs);
  for (const expected of ['id="api-docs-page"', 'API-dokumentaatio', 'Sisältö', 'id="quick-start"',
    'href="#quick-start"', 'class="headerlink"', 'href="/api-docs/openapi.yaml"',
    '<table>', '<pre tabindex="0"><code class="language-json">']) {
    assert(apiDocsBody.includes(expected), expected);
  }
  assert(!apiDocsBody.includes('public-page-header__kicker'));
  assert(!apiDocsBody.includes('pride-noscript'), 'The full API document is already readable without JavaScript');
  assert.deepEqual(bootstrap(apiDocs.html).route, { name: 'api-docs' });
  assert(!('apiDocs' in bootstrap(apiDocs.html)), 'Do not duplicate Markdown HTML in the bootstrap');
  for (const block of apiDocsBody.matchAll(/<pre\b[^>]*>/g)) assert(block[0].includes('tabindex="0"'));
  for (const link of apiDocsBody.matchAll(/class="headerlink" href="#([^"]+)"/g)) {
    assert(apiDocsBody.includes(`id="${link[1]}"`), link[1]);
  }
  assert.equal((await page({ path: '/api-docs/', headOnly: true })).status, 200);
  for (const path of ['/api-docs', '/api-docs/openapi.yaml', '/api-docs/extra', '/api-docs//']) {
    assert.equal((await page({ path })).status, 404, `${path} remains outside the host`);
  }
  const routing = readFileSync(`${root}/deploy/apache/react-ssr-routing.conf`, 'utf8');
  assert(routing.includes('RewriteCond %{REQUEST_METHOD} "^(GET|HEAD)$"\nRewriteRule "^/api-docs/$" "http://127.0.0.1:8090/api-docs/" [P,L]'));
  console.log('PASS: API docs render static Markdown, TOC, tables, focusable code and existing SEO; exact GET/HEAD routing retains Flask YAML and slash redirect');
  const contactReads = [];
  let contactMode = 'ok';
  let minted = 0;
  const contactSessions = createServer((req, res) => {
    const url = new URL(req.url, 'http://session.test');
    contactReads.push({ scoped: url.searchParams.get('contact_form') === '1', cookie: req.headers.cookie ?? null });
    if (contactMode === 'down') { res.writeHead(503); res.end(); return; }
    const body = { authenticated: false, locale: 'fi', locales: [{ code: 'fi', name: 'Suomi' }], role: 'guest' };
    const headers = { 'Content-Type': 'application/json' };
    if (url.searchParams.get('contact_form') === '1') {
      minted++;
      body.contact_form = { enabled: contactMode !== 'disabled', csrf_token: String(minted).padStart(43, 'T'),
        messages: contactMode === 'sent' ? [['success', 'Yhteydenottopyyntö välitetty onnistuneesti!']] : [],
        limits: { name_max: 120, email_max: 254, message_min: 10, message_max: 5000 } };
      headers['Set-Cookie'] = `session=visitor-${minted}; HttpOnly; Path=/; SameSite=Lax`;
    }
    res.writeHead(200, headers);
    res.end(JSON.stringify(body));
  });
  await new Promise(resolve => contactSessions.listen(0, '127.0.0.1', resolve));
  try {
    const contact = changes => page({ path: '/contact', sessionUrl: `http://127.0.0.1:${contactSessions.address().port}/session`, ...changes });
    const [first, second] = await Promise.all([contact(), contact()]);
    for (const [index, result] of [first, second].entries()) {
      assert.equal(result.status, 200);
      assert.equal(result.headers['Cache-Control'], 'private, no-store');
      assert.equal(result.headers['Set-Cookie'].length, 1);
      assert.match(result.headers['Set-Cookie'][0], /^session=visitor-\d; HttpOnly/);
      assert(result.html.includes(`value="${result.headers['Set-Cookie'][0].match(/visitor-(\d)/)[1].padStart(43, 'T')}"`),
        'Each visitor receives the cookie that belongs to their own token');
    }
    assert.notDeepEqual(first.headers['Set-Cookie'], second.headers['Set-Cookie']);
    const tokenOf = result => result.html.match(/name="csrf_token" value="([^"]+)"/)[1];
    assert.notEqual(tokenOf(first), tokenOf(second), 'Concurrent anonymous visitors never share a form token');
    assert.equal(contactReads.filter(read => read.scoped && read.cookie === null).length, 2,
      'Each cookieless visitor gets its own scoped session read');
    const body = first.html.split('<body>')[1].split('<script type="application/json"')[0];
    for (const text of ['Ota yhteyttä', 'action="/contact"', 'method="post"', 'name="website"', 'name="subject"',
      'value="Tuki"', 'maxLength="5000"', 'minLength="10"', 'tuki@mielenosoitukset.fi']) assert(body.includes(text), text);
    assert(first.html.includes('rel="canonical" href="https://example.test/contact"'));
    assert(!body.includes('site-hero__eyebrow'));
    const before = contactReads.length;
    const head = await contact({ headOnly: true });
    assert.equal(head.status, 200);
    assert(contactReads.slice(before).every(read => !read.scoped), 'HEAD must not mint a token');
    const returning = await contact({ cookie: 'session=visitor-1' });
    assert.equal(contactReads.at(-1).cookie, 'session=visitor-1');
    assert.notEqual(tokenOf(returning), tokenOf(first));
    contactMode = 'sent';
    const sent = await contact({ cookie: 'session=visitor-1' });
    assert.match(sent.html, /role="status"[^>]*><span class="flash-text">Yhteydenottopyyntö välitetty onnistuneesti!/);
    contactMode = 'disabled';
    const disabled = await contact();
    assert(disabled.html.includes('tilapäisesti poissa käytöstä') && !disabled.html.includes('id="contact-form"'));
    assert(!disabled.html.includes('href="#contact-form-section"'), 'Disabled contact form must not have an option card');
    contactMode = 'down';
    const down = await contact();
    assert.equal(down.status, 200);
    assert(down.html.includes('Lomaketta ei voitu ladata') && !down.html.includes('id="contact-form"'));
    assert.equal(down.headers['Set-Cookie'], undefined);
  } finally { contactSessions.close(); }
  console.log('PASS: contact page mints a private per-visitor form token, forwards the session cookie, skips HEAD and degrades to email');
  const follow = await page({ path: '/seuraa' });
  assert.equal(follow.status, 200);
  for (const text of ['Seuraa mielenosoituksia sähköpostilla', 'name="city"', 'name="tag"', 'name="email"', 'name="frequency"',
    'name="consent"', 'name="hp_trap"', 'rel="canonical" href="https://example.test/seuraa"']) {
    assert(follow.html.includes(text), `Follow page lacks ${text}`);
  }
  assert.equal(follow.headers['Referrer-Policy'], 'no-referrer');
  assert(follow.html.includes('Tilaus tarvitsee JavaScriptin'), 'Follow page needs the no-script notice');
  console.log('PASS: follow page renders the signup form with no referrer and the no-script notice');
  let fundState = { status: 503, body: {} };
  let campaignState = { status: 200, body: { published: false } };
  const campaignApi = createServer((req, res) => {
    if (req.url === '/api/fundraising/details') {
      res.writeHead(fundState.status, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify(fundState.body));
      return;
    }
    if (req.url !== '/api/campaign/publication') { res.writeHead(404); res.end(); return; }
    res.writeHead(campaignState.status, { 'Content-Type': 'application/json; charset=utf-8' });
    res.end(JSON.stringify(campaignState.body));
  });
  await new Promise(resolve => campaignApi.listen(0, '127.0.0.1', resolve));
  try {
    const campaign = changes => page({ path: '/kampanja/', apiReadBase: `http://127.0.0.1:${campaignApi.address().port}/api`, ...changes });
    for (const state of [{ status: 200, body: { published: false } }, { status: 200, body: { published: 'true' } },
      { status: 503, body: {} }, { status: 200, body: [] }]) {
      campaignState = state;
      const hidden = await campaign();
      assert.equal(hidden.status, 302, JSON.stringify(state));
      assert.equal(hidden.redirect, '/users/auth/login?next=%2Fkampanja%2F');
      assert.equal(hidden.headers['Cache-Control'], 'private, no-store');
    }
    campaignState = { status: 200, body: { published: false } };
    const preview = await campaign({ cookie: 'session=alice' });
    assert.equal(preview.status, 200);
    assert.equal(preview.headers['Cache-Control'], 'private, no-store');
    assert.equal(preview.headers['X-Robots-Tag'], 'noindex, nofollow');
    assert.match(preview.html, /<meta name="robots" content="noindex, nofollow" \/>/);
    campaignState = { status: 200, body: { published: true } };
    const live = await campaign();
    assert.equal(live.status, 200);
    assert.equal(live.headers['Cache-Control'], 'private, no-store');
    assert.equal(live.headers['X-Robots-Tag'], undefined);
    const body = live.html.split('<body>')[1].split('<script type="application/json"')[0];
    assert(body.includes('Mielenosoitukset.fi näkyviin kymmeniin kaupunkeihin') && body.includes('id="vapaaehtoiseksi"') && !body.includes('id="newsletter"'));
    for (const id of ['auta', 'mita', 'kerays', 'aikataulu', 'lahde', 'avajaiset', 'pride', 'ukk']) assert(body.includes(`id="${id}"`), `campaign section ${id}`);
    assert.equal((body.match(/<details>/g) || []).length, 8 + 1, 'eight FAQ items and the share text');
    assert(body.includes('/pride-nakyvaksi#banderolli') && body.includes('/static/kampanja/sticker-2026-fi.png'));
    assert(!/!/.test(body.replace(/<[^>]*>/g, '')), 'No exclamation marks in the page text');
    // The phase follows the Helsinki date from the shared configuration, chosen by the server.
    const dayOf = offset => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki' }).format(new Date(Date.now() + offset * 86_400_000));
    const bodyOfCampaign = r => r.html.split('<body>')[1].split('<script type="application/json"')[0];
    const order = html => ['id="kerays"', 'id="mita"'].map(marker => html.indexOf(marker));
    fundState = { status: 200, body: { start_date: dayOf(1), end_date: dayOf(60) } };
    const before = bodyOfCampaign(await campaign());
    assert(before.includes('Seuraavaksi') && !before.includes('Tässä ollaan nyt') && before.includes('Tilaa muistutus') && !before.includes('Lahjoita keräykseen'));
    assert(order(before)[1] < order(before)[0], 'Collection info stays below "Mistä on kyse" before opening');
    fundState = { status: 200, body: { start_date: dayOf(0), end_date: dayOf(60) } };
    const opened = bodyOfCampaign(await campaign());
    assert(opened.includes('Tässä ollaan nyt') && opened.includes('Lahjoita keräykseen') && !opened.includes('Tilaa muistutus'));
    assert(order(opened)[0] < order(opened)[1], 'Collection info moves above "Mistä on kyse" on the opening day');
    assert(!opened.includes('account') && !opened.includes('FI46'), 'No payment details on the campaign page');
    const bootstrapped = (await campaign()).html;
    assert(!bootstrapped.includes('FI46 5723'), 'The bootstrap carries no account number');
    const link = await campaign({ search: '?avajaiset=vahvista' });
    assert.equal(link.headers['X-Robots-Tag'], 'noindex, nofollow');
    assert.match(link.html, /<meta name="robots" content="noindex, nofollow" \/>/);
    // The opening interest form is off by default and appears only when the shared configuration turns it on.
    assert(!before.includes('id="ie"') && !opened.includes('id="ie"'), 'Opening form is off by default');
    fundState = { status: 200, body: { start_date: dayOf(0), end_date: dayOf(60), opening_interest_form: true } };
    const withForm = bodyOfCampaign(await campaign());
    assert(withForm.includes('id="ie"') && withForm.includes('Kerro halutessasi lisää') && withForm.includes('Sallin sähköpostiosoitteeni, paikkakuntani ja vapaaehtoiset vastaukseni käytön'));
    assert(withForm.includes('Ilmoittaudu kiinnostuneeksi'));
    fundState = { status: 200, body: { start_date: dayOf(-90), end_date: dayOf(-1) } };
    const closed = bodyOfCampaign(await campaign());
    assert(!closed.includes('Lahjoita keräykseen') && !closed.includes('Tilaa muistutus'));
    fundState = { status: 503, body: {} };
    assert(live.html.includes('rel="canonical" href="https://example.test/kampanja/"'));
    assert(live.html.includes('og:image" content="https://example.test/static/kampanja/og-banner.png"'));
    assert(live.html.includes('/static/css/campaign.css') && live.html.includes('/static/css/campaign-v2.css'));
    assert(body.includes('/kampanja/api/volunteers') || live.html.includes('/kampanja/api/volunteers'));
    assert.equal((await page({ path: '/kampanja' })).status, 404, 'Flask keeps the slash redirect');
    // The host renders the confirm page (button only); Apache does not route to it until the maintainer's go.
    assert.equal((await page({ path: '/kampanja/confirm/' })).status, 404, 'A confirm link without a token stays in Flask');
    // The fundraising page is public and independent of the campaign gate.
    const fundraising = changes => campaign({ path: '/ker%C3%A4ys', ...changes });
    const dayHelsinki = offset => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki' }).format(new Date(Date.now() + offset * 86_400_000));
    const bodyOf = r => r.html.split('<body>')[1].split('<script type="application/json"')[0];
    campaignState = { status: 200, body: { published: false } };
    const closedFund = { publication_state: 'active', details_confirmed: true, collection_number: 'RA/2026/0000',
      recipient: 'Testiyhdistys', iban: 'FI00 0000 0000 0000 00', bic: 'TESTFIHH', area: 'Koko Suomi Ahvenanmaata lukuun ottamatta',
      mobilepay_links: [], end_date: dayHelsinki(60) };
    // Pre-launch: first day is tomorrow. No account, noindex, calendar download only.
    fundState = { status: 200, body: { ...closedFund, start_date: dayHelsinki(1) } };
    const reminderLink = await fundraising({ search: '?muistutus=vahvista' });
    assert.equal(reminderLink.headers['X-Robots-Tag'], 'noindex, nofollow', 'Reminder links are never indexed');
    assert.match(reminderLink.html, /<meta name="robots" content="noindex, nofollow" \/>/);
    const pre = await fundraising();
    assert.equal(pre.status, 200, 'Public without login or campaign publication');
    assert.equal(pre.headers['Cache-Control'], 'private, no-store');
    assert.equal(pre.headers['X-Robots-Tag'], 'noindex, follow');
    assert.match(pre.html, /<meta name="robots" content="noindex, follow" \/>/);
    const preBody = bodyOf(pre);
    for (const text of ['Pienkeräys aukeaa', 'Keräyksen tiedot', 'RA/2026/0000',
      'Koko Suomi Ahvenanmaata lukuun ottamatta',
      'Miksi tämä keräys', 'vasta, kun ne ovat jo ohi', 'Mihin raha menee', 'Tarroja kymmeniin kaupunkeihin', '12 banderollia', 'Jos varoja jää yli', 'Virallinen käyttötarkoitus', 'Tampereen Tapahtuma- ja mediarenessanssi ry', 'äänentoistolaitteita',
      'palvelin ja ylläpito', '<details class="fundraising-official">']) assert(preBody.includes(text), text);
    assert(!/€|euro/i.test(preBody), 'No euro amounts on the page');
    assert(!/Turku|Kirkkonummi|Noin 1 000|Noin 500|tarraa:/.test(preBody), 'No per-city sticker quantities');
    for (const text of ['FI00 0000 0000 0000 00', 'TESTFIHH', 'Näin lahjoitat', 'Kopioi tilinumero', 'Tilinumero (IBAN)']) assert(!pre.html.includes(text), `pre-launch leaks ${text}`);
    // Open: first day is today. Account, BIC and copy button appear; indexable.
    fundState = { status: 200, body: { ...closedFund, start_date: dayHelsinki(0) } };
    const open = await fundraising();
    assert.equal(open.headers['X-Robots-Tag'], undefined);
    assert.match(open.html, /<meta name="robots" content="index, follow" \/>/);
    const openBody = bodyOf(open);
    for (const text of ['Näin lahjoitat', 'FI00 0000 0000 0000\u00a000', 'TESTFIHH', 'Kopioi tilinumero', 'RA/2026/0000']) assert(openBody.includes(text), text);
    assert(!openBody.includes('mobilepay'), 'No MobilePay link when none is configured');
    for (const text of ['Saaja', 'Testiyhdistys', 'Kopioi saajan nimi', 'Kopioi tilinumero', 'Kopioi BIC', 'Kopioi viesti', 'Kysy lisää', 'Jaa sivu', 'href="#lahjoita"']) assert(openBody.includes(text), text);
    assert(!/<svg[^>]*QR-koodi/.test(openBody), 'No QR code without a MobilePay link');
    fundState = { status: 200, body: { ...closedFund, start_date: dayHelsinki(0), mobilepay_active: 2,
      mobilepay_links: [{ label: 'a', url: 'https://qr.mobilepay.fi/box/one/pay-in' }, { label: 'b', url: 'https://qr.mobilepay.fi/box/two/pay-in' }] } };
    const boxed = bodyOf(await fundraising());
    assert(boxed.includes('box/two/pay-in') && !boxed.includes('box/one/pay-in') && boxed.includes('Lahjoita MobilePaylla'), 'Only the active MobilePay box is shown');
    assert.equal((boxed.match(/qr\.mobilepay\.fi/g) ?? []).length, 2, 'Active box link: donate button and sticky bar');
    assert(/<svg[^>]*aria-label="QR-koodi/.test(boxed) && boxed.includes('fundraising-sticky'), 'QR code and sticky bar for the active box');
    fundState = { status: 200, body: { ...closedFund, start_date: dayHelsinki(0) } };
    for (const text of ['Pienkeräys aukeaa', 'Lisää kalenteriin', 'data:text/calendar', 'Muistutus']) assert(!openBody.includes(text), `open page keeps ${text}`);
    // The page makes no fundraising link on its own routes: nothing here links it from other pages.
    fundState = { status: 503, body: {} };
    const bundled = await fundraising();
    assert.equal(bundled.status, 200);
    assert.equal(bootstrap(bundled.html).fundraising, undefined, 'Unreachable API: bundled details, nothing embedded');
    assert.match(bootstrap(bundled.html).today, /^\d{4}-\d{2}-\d{2}$/);
    assert(bundled.html.includes('rel="canonical" href="https://example.test/ker%C3%A4ys"'));
    fundState = { status: 200, body: [] };
    assert.match(bodyOf(await fundraising()), /datetime="2026-11-16"/i, 'Malformed API answer falls back to the bundled file');
    for (const path of ['/ker%C3%A4ys', '/keräys']) assert.equal((await fundraising({ path })).status, 200, path);
  } finally { campaignApi.close(); }
  console.log('PASS: campaign keeps the publication gate; fundraising is public with a pre-launch state that hides the account and is noindex until the first collection day');
  const { fundraisingDetails, fundraisingExtras, activeMobilepayUrl, readReminderLink } = await import(pathToFileURL(`${root}/frontend/dist/server/render.js`));
  const parity = JSON.parse(readFileSync(`${root}/tests/fixtures/fundraising_parity.json`, "utf8"));
  for (const item of parity) {
    const got = fundraisingDetails(item.input, item.today);
    assert.deepEqual(Object.fromEntries(Object.entries(got).sort()), item.expected, item.name);
  }
  const ex = (start, today) => fundraisingExtras({ start_date: start, end_date: '2027-02-15' }, today);
  assert.equal(ex('2026-11-16', '2026-11-15').pre_launch, true, 'Day before opening is pre-launch');
  assert.equal(ex('2026-11-16', '2026-11-16').pre_launch, false, 'Opening day is open');
  assert.equal(ex('2026-11-16', '2026-11-17').pre_launch, false);
  assert.equal(fundraisingExtras({ planned_start_date: '2026-11-16' }, '2026-11-15').pre_launch, true, 'Planned date counts while unconfirmed');
  assert.equal(fundraisingExtras({}, '2026-11-15').pre_launch, false, 'No date: never pre-launch');
  assert.equal(fundraisingExtras({ start_date: 'bad' }, '2026-11-15').opens_date, null);
  const boxes = [{ url: 'https://a.test/1' }, { url: 'https://a.test/2' }, { url: '' }];
  assert.equal(activeMobilepayUrl(boxes, 1), 'https://a.test/1');
  assert.equal(activeMobilepayUrl(boxes, 2), 'https://a.test/2');
  assert.equal(activeMobilepayUrl(boxes, 3), 'https://a.test/1', 'Empty active box falls back to the first usable one');
  assert.equal(activeMobilepayUrl(boxes, 9), 'https://a.test/1');
  assert.equal(activeMobilepayUrl([{ url: '' }], 1), '');
  assert.equal(fundraisingExtras({ mobilepay_active: 2 }).mobilepay_active, 2);
  assert.equal(fundraisingExtras({ mobilepay_active: 'x' }).mobilepay_active, 1);
  assert.equal(fundraisingExtras({ mobilepay_active: 0 }).mobilepay_active, 1);
  // The links the reminder mails send (mielenosoitukset_fi/utils/fundraising_reminder.py).
  const mailLink = (url) => { const u = new URL(url); return readReminderLink(u.search, u.hash); };
  assert.deepEqual(mailLink('https://example.test/ker%C3%A4ys?muistutus=vahvista#t=abc'), { mode: 'vahvista', token: 'abc' });
  assert.deepEqual(mailLink('https://example.test/ker%C3%A4ys?muistutus=peru#t=abc'), { mode: 'peru', token: 'abc' });
  assert.equal(mailLink('https://example.test/ker%C3%A4ys?muistutus=muu#t=abc'), null);
  assert.equal(mailLink('https://example.test/ker%C3%A4ys'), null);
  console.log(`PASS: fundraising rules match the Python implementation on ${parity.length} shared cases`);
} finally {
  await new Promise(resolve => sessionServer.close(resolve));
  await new Promise(resolve => homeApi.close(resolve));
}

// Detail route: one projected API read for the head, no body rendering.
const detailId = '66fa58601102367d5d52887f';
const longDescription = `<p>${'Pitkä kuvaus '.repeat(40)}</p>`;
const publicReads = [];
const localReads = [];
// Relative dates keep the selection and index assertions stable over time.
const day = offset => new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
const seriesParent = '66fa58601102367d5d528000';
const organizationId = '66fa58601102367d5d528099';
const farParent = '66fa58601102367d5d528001';
const orphanParent = '66fa58601102367d5d528002';
const childUpcoming = '66fa58601102367d5d528010';
const childPast = '66fa58601102367d5d528011';
const childCancelled = '66fa58601102367d5d528012';
const orphanChild = '66fa58601102367d5d528013';
const farChild = '66fa58601102367d5d528014';
const archivedChild = '66fa58601102367d5d528015';
// Live fixture state: cancellations happen between two renders, and the host must
// show them at once, as the API does after its own caches are cleared.
const live = { flipCancelled: false, flipLinkedCancelled: false, childCancelled: false, flipDown: false };
const flipId = '66fa58601102367d5d528095';
const hostileId = '66fa58601102367d5d528096';
// Hostile values: script-closing text, comment openers, the two JavaScript line
// separators, markup, and links that must never become executable or off-site.
const hostileText = 'Paha </script><!-- \u2028 \u2029 <b>x</b> & "q" \'a\' >';
const hostileFields = {
  _id: hostileId, title: hostileText, address: `</script><img src=x onerror=alert(1)> ${hostileText}`,
  city: '"><img src=x onerror=alert(2)>', facebook: 'javascript:alert(3)',
  tags: ['"><img src=x onerror=alert(4)>', hostileText],
  organizers: [
    { name: hostileText, email: null, logo: 'javascript:alert(5)', is_private: false, website: 'javascript:alert(6)', organization_id: null },
    { name: 'Off-site', email: null, logo: '//evil.example/logo.png', is_private: false, website: '//evil.example/x', organization_id: null },
    { name: 'Data', email: null, logo: 'data:image/svg+xml,<svg onload=alert(7)>', is_private: false, website: 'data:text/html,x', organization_id: null },
  ],
};
const seriesOccurrences = [
  { id: childUpcoming, slug: 'occurrence-a', date: day(30), start_time: '14:00', end_time: '15:00', cancelled: false },
  { id: childPast, slug: 'occurrence-b', date: day(-30), start_time: '10:00', end_time: '11:00', cancelled: false },
  { id: childCancelled, slug: 'occurrence-c', date: day(31), cancelled: true },
];
// Children resolve by id or slug, and know their parent series.
const children = {
  'occurrence-a': { id: childUpcoming, parent: seriesParent },
  'occurrence-b': { id: childPast, parent: seriesParent },
  'archived-child': { id: archivedChild, parent: seriesParent, date: day(-900) },
  'orphan-child': { id: orphanChild, parent: orphanParent },
  [childUpcoming]: { id: childUpcoming, parent: seriesParent, slug: 'occurrence-a' },
  [childPast]: { id: childPast, parent: seriesParent, slug: 'occurrence-b' },
  [childCancelled]: { id: childCancelled, parent: seriesParent, slug: 'occurrence-c', cancelled: true },
  [archivedChild]: { id: archivedChild, parent: seriesParent, slug: 'archived-child', date: day(-900) },
  [orphanChild]: { id: orphanChild, parent: orphanParent, slug: 'orphan-child' },
};
function createApi(log) {
  return createServer((req, res) => {
    const url = new URL(req.url, 'http://api.test');
    log.push(req.url);
    const identifier = decodeURIComponent(url.pathname.split('/').pop() ?? '');
    const send = (status, body) => {
      res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(JSON.stringify(body));
    };
    if (identifier === 'home') {
      return send(200, { events: [{ _id: detailId, title: 'Test event', detail_url: '/demonstration/may-day-2026' }], recommended: false });
    }
    if (url.pathname === '/api/cities') {
      return send(200, { day: day(0), cities: [...cityCatalog].reverse().map(city => ({ ...city,
        demo_count: 5, today_count: city.key === 'akaa' ? 0 : city.key === 'alajarvi' ? 1 : 2,
        upcoming_count: city.key === 'akaa' ? 0 : city.key === 'alajarvi' ? 1 : 3 })), private: 'DO-NOT-BOOTSTRAP' });
    }
    if (url.pathname === '/api/calendar/2028/2') {
      return send(200, { year: 2028, month: 2, ...(url.searchParams.get('city') ? {city:url.searchParams.get('city')} : {}), total: 2, days: [{ date: '2028-02-29', count: 2 }] });
    }
    if (url.pathname === '/api/calendar/2028') {
      const city = url.searchParams.get('city');
      return send(200, {year:2028,month:0,...(city ? {city} : {}),total:city ? 2 : 3,
        days:[{date:'2028-02-29',count:2},...(!city ? [{date:'2028-12-31',count:1}] : [])]});
    }
    if (url.pathname.startsWith('/api/organizations/')) {
      if (identifier !== organizationId) return send(404, { error: 'organization not found' });
      return send(200, { _id: organizationId, name: 'Test Organization', description: 'Public profile',
        email: 'public@example.test', website: 'https://example.test', logo: '', verified: false,
        social_media_links: {}, invitations: ['private@example.test'], members: ['private-user'] });
    }
    if (url.pathname === '/api/demonstrations') {
      // Cards as the Go API links them: an occurrence of a public series points
      // at the series page, one of a missing series and a standalone event at
      // their own pages.
      if (url.searchParams.get('tag') === 'linkcheck') return send(200, { page: 1, per_page: 12, total: 3, total_pages: 1,
        result_start: 1, result_end: 3, results: [
          { _id: childUpcoming, title: 'Series occurrence', slug: 'occurrence-a', parent: seriesParent, date: day(30),
            detail_url: `/demonstration/${seriesParent}/children?occurrence=occurrence-a` },
          { _id: orphanChild, title: 'Orphan occurrence', slug: 'orphan-child', parent: orphanParent, date: day(30),
            detail_url: '/demonstration/orphan-child' },
          { _id: detailId, title: 'Standalone event', slug: 'may-day-2026', date: day(30), detail_url: '/demonstration/may-day-2026' },
        ] });
      if (url.searchParams.get('per_page') === '20') return send(200, { page: Number(url.searchParams.get('page')), per_page: 20,
        total: 21, total_pages: 2, result_start: 21, result_end: 21,
        results: [{ _id: detailId, title: 'Selected calendar event', date: url.searchParams.get('date_start'), detail_url: `/demonstration/${detailId}` }] });
      return send(200, { page: 1, per_page: 12, total: 1, total_pages: 1, result_start: 1, result_end: 1,
        results: [{ _id: detailId, title: 'Test listing event', start_time: '12:00', end_time: '14:00' }] });
    }
    if (url.pathname.endsWith('/related')) {
      const owner = decodeURIComponent(url.pathname.split('/').at(-2) ?? '');
      if (owner === flipId) return send(200, { related: [{ id: '66fa58601102367d5d5288ab', title: 'Flip linked',
        slug: 'flip-linked', date: '2026-12-02', city: 'Tampere', cancelled: live.flipLinkedCancelled }] });
      if (owner === hostileId) return send(200, { related: [{ id: '66fa58601102367d5d5288ac', title: hostileText,
        slug: 'javascript:alert(8)', date: '2026-12-02', city: hostileText }] });
      return send(200, { related: owner === detailId
        ? [{ id: '66fa58601102367d5d5288aa', title: 'Linked event', slug: 'linked-event', date: '2026-12-02', city: 'Tampere' }] : [] });
    }
    if (url.pathname.includes('/series/')) {
      if (identifier === orphanParent) return send(404, { error: 'series not found' });
      if (identifier === farParent) {
        return send(200, { id: farParent, occurrences: [{ id: farChild, slug: 'far-child', date: day(900), cancelled: false }] });
      }
      if (identifier === seriesParent) return send(200, { id: seriesParent, occurrences: seriesOccurrences });
      return send(404, { error: 'series not found' });
    }
    if (identifier === 'slow') return; // never answers; the host must give up
    if (identifier === 'broken') { res.writeHead(503); res.end('{}'); return; }
    if (identifier === 'nonpublic') return send(404, { error: 'demonstration not found' });
    if (identifier === '66fa58601102367d5d528090') return send(404, { error: 'demonstration not found' });
    if (identifier === '66fa58601102367d5d528091') return send(503, {});
    if (identifier === '66fa58601102367d5d528092') return send(200, { _id: identifier });
    if (identifier === '66fa58601102367d5d528093') return;
    const child = children[identifier];
    if (child) {
      return send(200, { _id: child.id, title: 'Test occurrence', description: 'Kuvaus',
        slug: child.slug ?? identifier, parent: child.parent, date: child.date ?? day(30),
        start_time: '14:00', end_time: '15:00', cancelled: child.id === childUpcoming ? live.childCancelled : child.cancelled ?? false, city: 'Helsinki',
        address: 'Mannerheimintie 1', preview_image: null, tags: [], organizers: [] });
    }
    const doc = {
      _id: detailId, title: 'Test event', description: longDescription,
      slug: identifier === detailId ? 'may-day-2026' : identifier,
      running_number: 4242, date: identifier === 'far-future' ? day(900) : '2026-12-01',
      start_time: '14:00', end_time: '15:00', cancelled: identifier === 'cancelled-event',
      city: 'Helsinki', address: 'Mannerheimintie 1', preview_image: null, parent: null,
      description_html: identifier === 'old-payload' ? undefined : '<p>Palvelimen kuvaus</p>',
      tags: ['rauha'], organizers: [{ name: 'Rauhanliike', email: null, logo: null, is_private: false, website: null, organization_id: null }],
      suggestion: { title: 'Alkuperäinen <otsikko>', date: '2026-12-01', start_time: '14:00', end_time: '',
        city: 'Helsinki', address: 'Mannerheimintie 1', facebook: '', tags: 'rauha, ilmasto', route: 'Tori, Katu, Tori',
        organizers: 'Järjestö (public@example.test, https://example.test)\nToinen',
        description_markdown: 'Ensimmäinen kappale.\n\n**Tärkeä** lisätieto.\n\n<script>alert(1)</script>' },
    };
    if (identifier === 'uploaded-picture') {
      doc.cover_picture = 'https://cdn.example/DEM/demo_pics-7.jpg';
      doc.preview_image = 'https://cdn.example/DEM/demo_preview-10.jpg';
    }
    if (identifier === 'generated-only') {
      doc.cover_picture = 'https://cdn.example/DEM/demo_preview-3.jpg';
      doc.preview_image = 'https://cdn.example/DEM/demo_preview-10.jpg';
    }
    if (identifier === 'flip-event') {
      if (live.flipDown) { res.writeHead(503); res.end('{}'); return; }
      doc._id = flipId;
      doc.cancelled = live.flipCancelled;
    }
    if (identifier === 'hostile-event') Object.assign(doc, hostileFields);
    if (identifier === '66fa58601102367d5d528094') {
      doc._id = identifier;
      doc.suggestion.organizers = '';
      doc.suggestion.organizers_current = 'Public organizer';
    }
    send(200, doc);
  });
}
const publicApi = createApi(publicReads);
const localApi = createApi(localReads);
await new Promise(resolve => publicApi.listen(0, '127.0.0.1', resolve));
await new Promise(resolve => localApi.listen(0, '127.0.0.1', resolve));
const apiBase = `http://127.0.0.1:${publicApi.address().port}/api`;
// The server reads through the local address; the browser keeps the public one.
const apiReadBase = `http://127.0.0.1:${localApi.address().port}/api`;
let detailSessionReads = 0;
const detailSession = createServer((req, res) => {
  detailSessionReads++;
  const scopedId = new URL(req.url, 'http://session.test').searchParams.get('organization_id');
  res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
  // `session=anon-en` is a Flask session cookie of an anonymous visitor who chose
  // English: Flask reports it as not signed in, with a locale of its own.
  const anonymousSession = req.headers.cookie === 'session=anon-en';
  res.end(JSON.stringify({ authenticated: Boolean(req.headers.cookie) && !anonymousSession, name: null,
    locale: anonymousSession ? 'en' : 'fi',
    locales: [{ code: 'fi', name: 'Suomi' }], site_analytics_enabled: true, matomo_enabled: false,
    ...(scopedId && req.headers.cookie ? { organization: { id: scopedId,
      following: req.headers.cookie === 'session=alice', invited: false, has_messages: false,
      permissions: { EDIT_ORGANIZATION: req.headers.cookie === 'session=alice' } } } : {}) }));
});
await new Promise(resolve => detailSession.listen(0, '127.0.0.1', resolve));
const detailSessionUrl = `http://127.0.0.1:${detailSession.address().port}/session`;
const detailPage = (changes = {}) => page({ apiBase, apiReadBase, sessionUrl: detailSessionUrl, ...changes });
try {
  const event = await detailPage({ path: '/demonstration/may-day-2026' });
  assert.equal(event.status, 200);
  assert.match(event.html, /<title>Test event \| Mielenosoitukset\.fi<\/title>/);
  assert.match(event.html, /<link rel="canonical" href="https:\/\/example\.test\/demonstration\/may-day-2026">/);
  assert.match(event.html, /<meta name="robots" content="index, follow" \/>/);
  assert.match(event.html, /<script type="application\/ld\+json">\{"@context":"https:\/\/schema\.org","@type":"Event"/);
  assert.match(event.html, /"startDate":"2026-12-01T14:00"/);
  assert.match(event.html, /public-detail\.css/);
  assert.equal(event.headers?.['X-Robots-Tag'], undefined, 'Indexable detail pages set no robots header');
  const detailBootstrap = bootstrap(event.html).detail;
  const { event: renderedEvent, related, renderedAt, href, ...detailIds } = detailBootstrap;
  assert.deepEqual(detailIds, { id: detailId, identifier: 'may-day-2026',
    canonicalUrl: 'https://example.test/demonstration/may-day-2026' });
  // The essential facts are in the first response, outside scripts and the noscript fallback.
  const appText = html => {
    const start = html.indexOf('<div id="app">');
    const end = start < 0 ? -1 : html.indexOf('</div>\n<noscript>', start);
    return end < 0 ? '' : withoutElements(html.slice(start + '<div id="app">'.length, end), ['script', 'noscript']);
  };
  const body = appText(event.html);
  for (const text of ['<h1>Test event</h1>', '1. joulukuuta 2026', '14.00–15.00', 'Mannerheimintie 1, Helsinki', 'Rauhanliike',
    'Palvelimen kuvaus', 'Linked event', 'rauha</a>']) assert(body.includes(text), `Server-rendered detail contains ${text}`);
  assert(!body.includes('detail-loading'), 'No loading state in a server-rendered detail page');
  assert.equal(renderedEvent._id, detailId);
  assert.equal(renderedEvent.description_html, '<p>Palvelimen kuvaus</p>');
  assert.equal(renderedEvent.description, '', 'The bootstrap carries description_html only, not the raw description too');
  assert.equal(related.length, 1, 'Linked demonstrations are read with the page');
  assert(Number.isSafeInteger(renderedAt) && href === 'https://example.test/demonstration/may-day-2026');
  assert(!/<noscript><article/.test(event.html), 'The full fallback is not repeated under a server-rendered page');
  const cancelledPage = await detailPage({ path: '/demonstration/cancelled-event' });
  assert(appText(cancelledPage.html).includes('class="detail-cancelled"'), 'A cancellation is in the first response');

  // A cancellation shows on the very next request. The API clears its own caches
  // when an event is cancelled; the host must not answer from a copy of its own.
  const cancelNotice = 'class="detail-cancelled"';
  const reminderButton = 'Tilaa muistutus';
  const active = appText((await detailPage({ path: '/demonstration/flip-event' })).html);
  assert(!active.includes(cancelNotice) && active.includes(reminderButton) && active.includes('Flip linked</a>'));
  assert(!active.includes('class="is-cancelled"'), 'The linked event starts active');
  live.flipCancelled = true;
  live.flipLinkedCancelled = true;
  const flipped = appText((await detailPage({ path: '/demonstration/flip-event' })).html);
  assert(flipped.includes(cancelNotice), 'A cancelled event must never render as active, even right after a cached view');
  assert(!flipped.includes(reminderButton), 'A cancelled event offers no reminder');
  assert(flipped.includes('class="is-cancelled"'), 'A linked event cancelled since the last view shows as cancelled');
  live.flipCancelled = false;
  assert(!appText((await detailPage({ path: '/demonstration/flip-event' })).html).includes(cancelNotice),
    'A restored event shows as active again at once');
  // A brief API failure keeps the cached head (200) but not the body, which the
  // browser then reads itself: never a stale body, never a needless 503.
  live.flipDown = true;
  const down = await detailPage({ path: '/demonstration/flip-event' });
  live.flipDown = false;
  assert.equal(down.status, 200, 'A recent head survives an API hiccup');
  assert.equal(bootstrap(down.html).detail.event, undefined, 'Without a fresh read the server renders no body');
  assert(!appText(down.html).includes(reminderButton) && down.html.includes('<title>Test event | Mielenosoitukset.fi</title>'));

  // Escaping: the whole event is inlined in the bootstrap and rendered as markup.
  const hostile = await detailPage({ path: '/demonstration/hostile-event' });
  assert.equal(hostile.status, 200);
  const scripts = [...hostile.html.matchAll(/<script type="application\/(?:ld\+)?json"[^>]*>([\s\S]*?)<\/script>/g)].map(match => match[1]);
  assert.equal(scripts.length, 2, 'The bootstrap and the JSON-LD are both checked');
  for (const text of scripts) {
    assert(!/[<>&\u2028\u2029]/.test(text), 'Inline JSON carries no raw <, >, &, U+2028 or U+2029');
  }
  const hostileDetail = bootstrap(hostile.html).detail;
  assert.equal(hostileDetail.event.title, hostileText, 'The bootstrap parses back to the exact title');
  assert.equal(hostileDetail.related[0].title, hostileText);
  const hostileBody = appText(hostile.html);
  const urls = [...hostile.html.matchAll(/\b(?:href|src)="([^"]*)"/g)].map(match => match[1]);
  for (const url of urls) {
    assert(!/^\s*(javascript|data|vbscript):/i.test(url), `No executable link: ${url}`);
    assert(!url.startsWith('//') && !/^https?:\/\/evil\.example/.test(url), `No off-site link from event data: ${url}`);
  }
  assert(!/<img[^>]*onerror|<svg[^>]*onload|<b>x<\/b>/i.test(hostileBody), 'Event text is never markup');
  assert(hostileBody.includes('Paha &lt;/script&gt;&lt;!-- '), 'Event text is escaped where it is shown');
  // An older payload without description_html renders an empty description box; the browser fills it.
  const oldPayloadPage = await detailPage({ path: '/demonstration/old-payload' });
  const oldPayload = appText(oldPayloadPage.html);
  assert(oldPayload.includes('<div class="detail-prose"></div>') && oldPayload.includes('<h1>Test event</h1>'));
  assert.notEqual(bootstrap(oldPayloadPage.html).detail.event.description, '', 'Without description_html the browser needs the raw description');
  const description = event.html.match(/<meta name="description" content="([^"]*)"/)[1];
  assert(!description.includes('<p>'), 'Meta description must strip markup');
  assert(description.length <= 200 && description.endsWith('...'), 'Meta description is truncated like the shell');
  assert(detailSessionReads <= 1, 'Anonymous detail configuration is read at most once while cached');
  const readsAfterFirstPage = detailSessionReads;

  // og:image: an organizer's own picture, then the generated preview, then the site default.
  const ogImage = html => html.match(/<meta property="og:image" content="([^"]*)"/)[1];
  assert.equal(ogImage(event.html), 'https://example.test/static/images/og-default.jpg');
  assert.equal(ogImage((await detailPage({ path: '/demonstration/uploaded-picture' })).html),
    'https://cdn.example/DEM/demo_pics-7.jpg');
  assert.equal(ogImage((await detailPage({ path: '/demonstration/generated-only' })).html),
    'https://cdn.example/DEM/demo_preview-10.jpg');

  // A hex URL resolves and still advertises the canonical slug.
  const byId = await detailPage({ path: `/demonstration/${detailId}` });
  assert.equal(byId.status, 200);
  assert.equal(bootstrap(byId.html).detail.identifier, detailId);
  assert.equal(bootstrap(byId.html).detail.canonicalUrl, 'https://example.test/demonstration/may-day-2026');

  // Dates past the discovery horizon stay out of the index, in the head and header.
  const farFuture = await detailPage({ path: '/demonstration/far-future' });
  assert.equal(farFuture.status, 200);
  assert.match(farFuture.html, /<meta name="robots" content="noindex, follow" \/>/);
  assert.equal(farFuture.headers?.['X-Robots-Tag'], 'noindex, follow');

  // Anonymous visitors get 404; signed-in visitors keep the Flask preview path.
  assert.equal((await detailPage({ path: '/demonstration/nonpublic' })).status, 404);
  const preview = await detailPage({ path: '/demonstration/nonpublic', cookie: 'session=alice' });
  assert.equal(preview.status, 302);
  assert.equal(preview.redirect, '/demonstration/nonpublic?preview=1');
  const flagged = await detailPage({ path: '/demonstration/nonpublic', cookie: 'session=alice', search: '?preview=1' });
  assert.equal(flagged.status, 404, 'The flagged request must not redirect again');

  // A backend failure is a 503, never a shell that looks indexed.
  const broken = await detailPage({ path: '/demonstration/broken' });
  assert.equal(broken.status, 503);
  assert.equal(broken.headers?.['Retry-After'], '30');
  const started = performance.now();
  assert.equal((await detailPage({ path: '/demonstration/slow' })).status, 503);
  assert(performance.now() - started < 2500, 'The head read is bounded');

  // Sub-paths, a trailing slash and the bare route still belong to Flask.
  const unowned = ['/demonstration/may-day-2026/ics', '/demonstration/may-day-2026/children',
    '/demonstration/may-day-2026/', '/demonstration/'];
  const apiBefore = localReads.length;
  const readsBefore = detailSessionReads;
  for (const path of unowned) {
    assert.equal((await detailPage({ path })).status, 404, path);
  }
  assert.equal(localReads.length, apiBefore, 'Unowned paths must not query the API');
  assert.equal(detailSessionReads, readsBefore, 'Unowned paths must not read the session');
  assert(detailSessionReads >= readsAfterFirstPage, 'Detail pages do read the session summary');
  for (const read of localReads) {
    assert(read.includes('?lang=fi'), `The head read asks for the page language: ${read}`);
  }
  assert.equal(publicReads.length, 0, 'Server reads must use the local API address');

  // A repeated view reads the event again (its body shows the current status),
  // but no more than once: one event read and one linked-events read.
  const readsBeforeRepeat = localReads.length;
  const repeated = await detailPage({ path: '/demonstration/may-day-2026' });
  assert.equal(repeated.status, 200);
  assert.deepEqual(localReads.slice(readsBeforeRepeat).map(read => read.split('?')[0]),
    ['/api/demonstrations/may-day-2026', `/api/demonstrations/${detailId}/related`],
    'A repeat view reads the event and its linked events once each');

  // The home batch is read once by the server and inlined for the browser.
  const homeFirst = await detailPage({ path: '/' });
  assert.equal(homeFirst.status, 200);
  assert(homeFirst.html.includes('<title>Tulevat mielenosoitukset Suomessa | Mielenosoitukset.fi</title>'), 'Home title says what the site is');
  assert(homeFirst.html.includes('<meta property="og:title" content="Tulevat mielenosoitukset Suomessa | Mielenosoitukset.fi" />'));
  assert.equal(bootstrap(homeFirst.html).home.events.length, 1);
  assert.equal(bootstrap(homeFirst.html).config.apiBase, apiBase, 'The browser keeps the public API base');
  const homeReads = localReads.filter(read => read.includes('/home')).length;
  assert.equal(homeReads, 1, 'The home batch is read once');
  const homeAgain = await detailPage({ path: '/' });
  assert.equal(bootstrap(homeAgain.html).home.events.length, 1);
  assert.equal(localReads.filter(read => read.includes('/home')).length, homeReads, 'The home batch is cached');
  // The series page renders the selected occurrence with its own canonical.
  const seriesPage = await detailPage({ path: `/demonstration/${seriesParent}/children` });
  assert.equal(seriesPage.status, 200);
  const seriesBootstrap = bootstrap(seriesPage.html);
  assert.equal(seriesBootstrap.detail.id, childUpcoming, 'The next active occurrence is shown first');
  assert(appText(seriesPage.html).includes('<h1>Test occurrence</h1>') && appText(seriesPage.html).includes('class="detail-series"'),
    'The series page renders the occurrence and its navigation on the server');
  assert.equal(seriesBootstrap.detail.canonicalUrl,
    `https://example.test/demonstration/${seriesParent}/children`, 'Sharing uses the series URL');
  // The shown occurrence's status comes from a fresh read on a series page too.
  assert(!appText(seriesPage.html).includes('class="detail-cancelled"'));
  live.childCancelled = true;
  const cancelledOccurrence = appText((await detailPage({ path: `/demonstration/${seriesParent}/children` })).html);
  live.childCancelled = false;
  assert(cancelledOccurrence.includes('class="detail-cancelled"') && !cancelledOccurrence.includes('Tilaa muistutus'),
    'An occurrence cancelled since the last view never renders as active on its series page');
  assert.deepEqual(seriesBootstrap.series.occurrences.map(item => item.id),
    [childUpcoming, childCancelled, childPast], 'Upcoming, then cancelled and past occurrences');
  assert.equal(seriesBootstrap.series.occurrences[0].selected, true);
  assert.equal(seriesBootstrap.series.occurrences[0].url,
    `/demonstration/${seriesParent}/children?occurrence=occurrence-a`);
  assert.match(seriesPage.html,
    new RegExp(`<link rel="canonical" href="https://example.test/demonstration/${seriesParent}/children">`));
  assert.match(seriesPage.html, /<meta name="robots" content="index, follow" \/>/);
  assert.match(seriesPage.html, /"@type":"Event"/, 'The selected occurrence still carries structured data');

  const chosen = await detailPage({ path: `/demonstration/${seriesParent}/children`, search: '?occurrence=occurrence-b' });
  assert.equal(bootstrap(chosen.html).detail.id, childPast, 'A requested occurrence wins');

  const archived = await detailPage({ path: `/demonstration/${seriesParent}/children`, search: '?occurrence=archived-child' });
  assert.equal(bootstrap(archived.html).detail.id, archivedChild, 'An explicit archive link bypasses the chooser window');
  const cancelledChoice = await detailPage({ path: `/demonstration/${seriesParent}/children`, search: '?occurrence=occurrence-c' });
  assert.equal(bootstrap(cancelledChoice.html).detail.id, childCancelled, 'An explicit cancelled occurrence remains selectable');
  const foreignChoice = await detailPage({ path: `/demonstration/${seriesParent}/children`, search: '?occurrence=orphan-child' });
  assert.equal(bootstrap(foreignChoice.html).detail.id, childUpcoming, 'A foreign occurrence cannot override series membership');
  assert.equal((await detailPage({ path: `/demonstration/${seriesParent}/children`, search: '?occurrence=broken' })).status,
    503, 'An unavailable explicit selection does not silently show another event');
  const unchangedSeries = await detailPage({ path: `/demonstration/${seriesParent}/children` });
  assert.equal(bootstrap(unchangedSeries.html).series.occurrences.length, seriesOccurrences.length,
    'An explicit selection does not expand the shared cached chooser');

  // A public series redirects its occurrence URLs to the series page.
  const moved = await detailPage({ path: '/demonstration/occurrence-a' });
  assert.equal(moved.status, 301);
  assert.equal(moved.redirect, `/demonstration/${seriesParent}/children?occurrence=occurrence-a`);

  // An occurrence whose parent series is not public stands on its own.
  const orphan = await detailPage({ path: '/demonstration/orphan-child' });
  assert.equal(orphan.status, 200);
  assert.equal(bootstrap(orphan.html).detail.identifier, 'orphan-child');

  // A series without any date in the discovery window stays noindex.
  const farSeries = await detailPage({ path: `/demonstration/${farParent}/children` });
  assert.equal(farSeries.status, 200);
  assert.equal(farSeries.headers?.['X-Robots-Tag'], 'noindex, follow');
  assert.equal((await detailPage({ path: '/demonstration/nothex/children' })).status, 404,
    'A series parent must be an ObjectId');
  assert.equal((await detailPage({ path: `/demonstration/${orphanParent}/children` })).status, 404,
    'A nonpublic series is 404');
  // A cached card can still link an occurrence to a series that became private:
  // the public occurrence stands alone instead of a 404.
  const stalePrivateSeries = await detailPage({ path: `/demonstration/${orphanParent}/children`, search: '?occurrence=orphan-child' });
  assert.equal(stalePrivateSeries.status, 302);
  assert.equal(stalePrivateSeries.redirect, '/demonstration/orphan-child');
  const standalone = await detailPage({ path: '/demonstration/orphan-child' });
  assert.equal(standalone.status, 200, 'The occurrence of a private series renders on its own page, no redirect loop');
  assert.equal((await detailPage({ path: `/demonstration/${orphanParent}/children`, search: '?occurrence=nonpublic' })).status, 404,
    'A private occurrence of a private series stays 404');
  {
    // Edge caching: a response is marked cacheable only when every condition
    // holds, over every route kind x cookie x DNT x method x lockdown x flag.
    const cacheable = ['/', '/demonstrations', '/city/helsinki', '/tag/rauha', '/demonstration/may-day-2026',
      '/mielenosoitukset-tanaan', '/cities', '/info', '/privacy', `/organization/${organizationId}`, '/calendar/2028/2/',
      `/demonstration/${seriesParent}/children`];
    const never = ['/submit', '/contact', '/users/auth/login', '/users/auth/register', '/upcoming/translations/',
      '/status', '/auth/god', '/demonstration/nonpublic',
      '/demonstration/broken', '/kampanja/', '/developer', '/not-migrated'];
    const queries = [['/demonstrations', '?utm_source=x&fbclid=y', true], ['/demonstrations', '?page=2', false],
      ['/demonstration/may-day-2026', '?preview=1', false], ['/', '?lang=en', false],
      // A series page chooses its occurrence with ?occurrence= alone; other pages never accept it.
      [`/demonstration/${seriesParent}/children`, '?occurrence=occurrence-a', true],
      [`/demonstration/${seriesParent}/children`, '?occurrence=occurrence-a&utm_source=x', true],
      [`/demonstration/${seriesParent}/children`, '?occurrence=occurrence-a&page=2', false],
      [`/demonstration/${seriesParent}/children`, '?occurrence=occurrence-a&occurrence=occurrence-b', false],
      ['/demonstrations', '?occurrence=occurrence-a', false]];
    let marked = 0;
    const cases = [...cacheable.map(path => [path, '', true]), ...never.map(path => [path, '', false]), ...queries];
    for (const [path, search, eligible] of cases) {
      // `session=anon-en`: Flask says anonymous, but the page depends on the cookie
      // (its locale), so only the session-cookie guards keep it from being marked.
      for (const cookie of [undefined, 'session=alice', 'session=anon-en', '_pk_id.1=abc; cf_clearance=x']) {
        for (const dnt of [false, true]) {
          for (const method of ['GET', 'HEAD']) {
            for (const lockdown of [false, true]) {
              const result = await detailPage({ path, search, cookie, doNotTrack: dnt, headOnly: method === 'HEAD', publicUnavailable: lockdown });
              for (const enabled of [false, true]) {
                const headers = edgeHeaders({ enabled, method, candidate: result.edge, status: result.status,
                  sessionCookie: Boolean(cookie?.includes('session=')), doNotTrack: dnt, publicUnavailable: lockdown,
                  responseHeaders: result.headers, ttlSetting: undefined, now: new Date('2026-12-11T10:00:00Z') });
                const expected = enabled && eligible && method === 'GET' && !lockdown && !dnt && !cookie?.includes('session=');
                const label = `${path}${search} cookie=${cookie} dnt=${dnt} ${method} lockdown=${lockdown} flag=${enabled}`;
                assert.equal(Boolean(headers['Cloudflare-CDN-Cache-Control']), expected, label);
                if (!expected) { assert.deepEqual(headers, {}, label); continue; }
                marked++;
                assert.equal(result.status, 200, label);
                assert.equal(headers['Cloudflare-CDN-Cache-Control'], 'max-age=300', label);
                assert.match(headers['Cache-Tag'], /^html,html-(events|info)(,html-demo-[a-f0-9]{24})?$/, label);
                assert(!Object.keys(result.headers ?? {}).some(name => /^(set-cookie|cache-control)$/i.test(name)), label);
                const shared = bootstrap(result.html).session;
                assert.equal(shared.authenticated, false, label);
                assert.equal(shared.name, null, label);
                assert(!result.html.includes('logout_token'), label);
              }
            }
          }
        }
      }
    }
    assert(marked >= cacheable.length * 2, `cacheable pages must be marked (${marked})`);
    const detailTags = edgeHeaders({ enabled: true, method: 'GET', candidate: (await detailPage({ path: '/demonstration/may-day-2026' })).edge,
      status: 200, sessionCookie: false, doNotTrack: false, publicUnavailable: false, responseHeaders: {}, ttlSetting: '300' });
    assert.equal(detailTags['Cache-Tag'], `html,html-events,html-demo-${detailId}`, 'A detail page is tagged by its canonical id');
    // A series page is purged with every list (html-events) and by its selected occurrence.
    const seriesTags = edgeHeaders({ enabled: true, method: 'GET',
      candidate: (await detailPage({ path: `/demonstration/${seriesParent}/children`, search: '?occurrence=occurrence-a' })).edge,
      status: 200, sessionCookie: false, doNotTrack: false, publicUnavailable: false, responseHeaders: {}, ttlSetting: '300' });
    assert.equal(seriesTags['Cache-Tag'], `html,html-events,html-demo-${childUpcoming}`, 'A series page is tagged by its selected occurrence');
    const { edgeTtl } = await import(pathToFileURL(`${root}/frontend/dist/server/render.js`)).then(module => ({ edgeTtl: module.edgeTtl }));
    if (edgeTtl) {
      assert.equal(edgeTtl('300', new Date('2026-12-11T21:59:30Z')), 30, 'Edge lifetime stops at Helsinki midnight');
      assert.equal(edgeTtl('99999', new Date('2026-12-11T10:00:00Z')), 300, 'The edge lifetime is capped at 300 s');
      assert.equal(edgeTtl('600', new Date('2026-12-11T10:00:00Z')), 300, 'EDGE_HTML_TTL cannot raise the backstop');
      assert.equal(edgeTtl('30', new Date('2026-12-11T10:00:00Z')), 30);
      assert.equal(edgeTtl('nonsense', new Date('2026-12-11T10:00:00Z')), 300);
      assert.equal(edgeTtl('120', new Date('2026-07-01T20:59:00Z')), 60, 'Summer time midnight');
    }
    // The Go API empties every in-process page cache before an edge purge.
    await detailPage({ path: '/demonstration/may-day-2026' });
    const readsBeforeClear = localReads.length;
    assert(clearServerCaches() > 0, 'there was something to clear');
    await detailPage({ path: '/demonstration/may-day-2026' });
    assert(localReads.length > readsBeforeClear, 'A cleared cache reads the API again');
    console.log('PASS: edge caching marks only anonymous GET 200 pages of allowlisted routes without DNT, lockdown, session cookie, Set-Cookie or non-tracking query; TTL capped at Helsinki midnight; host caches clear');
  }
  console.log('PASS: detail head metadata, canonical, JSON-LD, noindex header, preview redirect, bounded 503, local read base, head and home caching, series page and occurrence redirect, unowned sub-paths');
  const beforeListing = localReads.filter(read => read.startsWith('/api/demonstrations?')).length;
  const listings = await Promise.all(Array.from({ length: 8 }, () => detailPage({ path: '/demonstrations', search: '?utm_source=review' })));
  assert(listings.every(result => bootstrap(result.html).listing.page.results.length === 1));
  assert(listings.every(result => {
    const event = bootstrap(result.html).listing.page.results[0];
    return event.start_time === '12:00' && event.end_time === '14:00';
  }), 'Finnish display formatting must not change the API/bootstrap clock values');
  // The first page of results is in the HTML, so the page paints before the bundle runs.
  assert.match(listings[0].html, /<div id="app"><a href="#main-content" class="skip-link">[^<]*<\/a><div class="public-header-ready">/);
  assert.match(listings[0].html, /class="[^"]*demo-card[^"]*"/, 'Listing results are server-rendered');
  assert.doesNotMatch(listings[0].html, /Ladataan mielenosoituksia/, 'Server-rendered listing must not show the loading placeholder');
  await detailPage({ path: '/demonstrations' });
  assert.equal(localReads.filter(read => read.startsWith('/api/demonstrations?')).length, beforeListing + 1,
    'Concurrent and warm listings coalesce and ignore campaign cache fragmentation');
  const cityPage = await detailPage({ path: '/city/helsinki', search: '?city=Tampere' });
  assert.match(cityPage.html, /Helsinki: Mielenosoitukset/);
  assert(localReads.some(read => read.startsWith('/api/demonstrations?') && read.includes('city=Helsinki')));
  const tagPage = await detailPage({ path: '/tag/rauha' });
  assert.match(tagPage.html, /#rauha: Mielenosoitukset/);
  assert.equal(bootstrap(tagPage.html).listing.page.total, 1);
  for (const path of ['/pride-nakyvaksi', '/pride', '/pride/']) {
    const pride = await detailPage({ path, search: '?tag=rauha&city=Tampere' });
    assert.equal(pride.status, 200);
    assert.match(pride.html, /<link rel="canonical" href="https:\/\/example.test\/pride-nakyvaksi">/);
    assert.match(pride.html, /<title>Pride näkyväksi \| Mielenosoitukset.fi<\/title>/);
    assert.match(pride.html, /leaflet\/leaflet.js/);
    assert.match(pride.html, /<noscript>[^]*Test listing event[^]*<\/noscript>/);
    assert.match(pride.html, /<noscript>[^]*Miksi Pride näkyväksi\?[^]*id="demo-guidelines"[^]*<\/noscript>/);
    assert.match(pride.html, /<noscript>[^]*Näytetään [^]*Kaikki mielenosoitukset[^]*<\/noscript>/);
    assert.match(pride.html, /<noscript>[^]*kun JavaScript on käytössä[^]*<\/noscript>/);
    assert.equal(bootstrap(pride.html).route.name, 'pride');
  }
  assert(localReads.some(read => read.startsWith('/api/demonstrations?') && read.includes('tag=pride') && read.includes('city=Tampere')
    && !read.includes('tag=rauha')), 'Pride keeps its fixed tag and accepts listing filters');
  console.log('PASS: listing bootstrap, query coalescing/cache, canonical city/tag titles and fixed scopes, Pride aliases');

  // Every event link a public page renders, in its markup, bootstrap or
  // structured data, answers 200 directly: no redirect before the page. The
  // occurrence path itself keeps its 301 for old external links.
  const eventLinks = new Map();
  const linkSources = [['/tag/linkcheck', ''], ['/', ''], [`/demonstration/${seriesParent}/children`, ''],
    [`/demonstration/${seriesParent}/children`, '?occurrence=occurrence-b'], ['/demonstration/may-day-2026', '']];
  for (const [path, search] of linkSources) {
    const source = await detailPage({ path, search });
    assert.equal(source.status, 200, `${path}${search}`);
    const text = source.html.replaceAll('&amp;', '&').replaceAll('\\u0026', '&');
    for (const match of text.matchAll(/(?:https:\/\/example\.test)?(\/demonstration\/[A-Za-z0-9_-]+(?:\/children)?(?:\?occurrence=[A-Za-z0-9_-]+)?)(?=["'#\s])/g)) {
      if (!match[1].includes('__')) eventLinks.set(match[1], `${path}${search}`);
    }
  }
  for (const expected of ['/demonstration/may-day-2026', '/demonstration/orphan-child',
    `/demonstration/${seriesParent}/children?occurrence=occurrence-a`, `/demonstration/${seriesParent}/children?occurrence=occurrence-b`]) {
    assert(eventLinks.has(expected), `The link check must see ${expected}`);
  }
  for (const [link, from] of eventLinks) {
    const target = new URL(link, 'https://example.test');
    const answer = await detailPage({ path: target.pathname, search: target.search });
    assert.equal(answer.status, 200, `${link} (rendered on ${from}) must answer 200 without a redirect, got ${answer.status} ${answer.redirect ?? ''}`);
  }
  // Old occurrence links still work, through the redirect.
  const oldLink = await detailPage({ path: '/demonstration/occurrence-a' });
  assert.equal(oldLink.status, 301);
  assert.equal(oldLink.redirect, `/demonstration/${seriesParent}/children?occurrence=occurrence-a`);
  console.log(`PASS: ${eventLinks.size} rendered event links answer 200 with no redirect; old occurrence links keep the 301`);
  {
    // The related list loads in the browser, so check its parser directly: a
    // series link from the Go API is kept, anything else falls back to the
    // occurrence's own path (which still answers through the 301).
    const { parseRelated } = await import(pathToFileURL(`${root}/frontend/dist/server/render.js`));
    const row = { id: 'a'.repeat(24), title: 'Viikko', slug: 'viikko-1' };
    const good = `/demonstration/${'b'.repeat(24)}/children?occurrence=viikko-1`;
    assert.equal(parseRelated({ related: [{ ...row, detail_url: good }] })[0].detail_url, good);
    for (const bad of ['//evil.example/x', `/DEMONSTRATION/${'b'.repeat(24)}/children?occurrence=x`,
      `/demonstration/${'b'.repeat(24)}/children?occurrence=x&preview=1`, 'https://evil.example/', `${good}#x`, '/demonstration/viikko-1']) {
      assert.equal(parseRelated({ related: [{ ...row, detail_url: bad }] })[0].detail_url, undefined, bad);
    }
    console.log('PASS: related list keeps only series links shaped like the Go API\'s');
  }
  const beforeCities = localReads.filter(read => read === '/api/cities').length;
  const cityDocuments = await Promise.all(Array.from({ length: 8 }, () => detailPage({ path: '/cities' })));
  assert.equal(localReads.filter(read => read === '/api/cities').length, beforeCities + 1);
  const directory = cityDocuments[0];
  assert.equal(directory.status, 200);
  assert.equal(bootstrap(directory.html).cities.cities[0].upcoming_count, 3);
  assert.match(directory.html, /<div id="app">[\s\S]*class="city-discovery"/, 'unfiltered directory is server-rendered');
  assert(!directory.html.includes('DO-NOT-BOOTSTRAP'));
  assert.match(directory.html, /<link rel="canonical" href="https:\/\/example.test\/cities">/);
  assert.equal((directory.html.match(/<title>/g) ?? []).length, 1);
  assert.match(directory.html, /"@type":"CollectionPage"/);
  assert.match(directory.html, /href="\/static\/css\/public-detail.css/);
  const directoryFallback = directory.html.match(/<noscript>(<article[^]*?)<\/noscript>/)[1];
  assert.match(directoryFallback, /Sivu toimii parhaiten, kun JavaScript on käytössä/);
  assert.doesNotMatch(directory.html, /Lista ei kata kaikkia Suomen kuntia/);
  assert.match(directoryFallback, /href="\/demonstrations"/);
  const sortedCities = [...cityCatalog].sort((first, second) => first.name.localeCompare(second.name, 'fi'));
  assert.deepEqual([...directoryFallback.matchAll(/data-city-key="([^"]+)"/g)].map(match => match[1]), sortedCities.map(city => city.key));
  assert.deepEqual([...directoryFallback.matchAll(/<h2[^>]*>([^<]+)<\/h2>/g)].map(match => match[1]),
    [...new Set(sortedCities.map(city => city.name.charAt(0).toLocaleUpperCase('fi')))]);
  assert.deepEqual([...directoryFallback.matchAll(/href="#city-letter-([^"]+)"/g)].map(match => match[1]),
    [...new Set(sortedCities.map(city => city.name.charAt(0).toLocaleUpperCase('fi')))]);
  for (const city of cityCatalog) {
    assert(directoryFallback.includes(`href="/city/${city.key}"`));
    assert.equal(directoryFallback.includes(`href="/city/${city.key}/tanaan"`), city.key !== 'akaa');
  }
  assert.match(directoryFallback, /3 tulevaa mielenosoitusta/);
  assert.match(directoryFallback, /class="city-upcoming" aria-hidden="true">\(3\)<\/span>/);
  assert(!directoryFallback.includes('Ei tulevia mielenosoituksia'));
  assert.match(directoryFallback, /href="\/city\/akaa"><span class="city-name">Akaa<\/span><\/a>/);
  assert.match(directoryFallback, /class="city-upcoming" aria-hidden="true">\(1\)<\/span>/);
  assert.match(directoryFallback, /class="city-link-context visually-hidden"> 1 tuleva mielenosoitus<\/span>/);
  assert.match(directoryFallback, /Tänään 2 mielenosoitusta/);
  const filteredDirectory = await detailPage({ path: '/cities', search: '?q=Helsinki&today=1&utm_source=test' });
  assert(!/<div id="app">[^<]*<[^>]*city-discovery/.test(filteredDirectory.html), 'filtered directory is client-rendered');
  assert.match(filteredDirectory.html, /<meta name="robots" content="noindex, follow"\s*\/?>/);
  assert.match(filteredDirectory.html, /<link rel="canonical" href="https:\/\/example.test\/cities">/);
  assert.equal((filteredDirectory.html.match(/data-city-key=/g) ?? []).length, cityCatalog.length);
  const todayDocument = await detailPage({ path: '/city/helsinki/tanaan', search: '?city=Tampere&date_start=2000-01-01&in_past=true&parent_id=foreign' });
  assert.equal(todayDocument.status, 200);
  assert.match(todayDocument.html, /Mielenosoitukset Helsingissä tänään/);
  const todayRead = localReads.filter(read => read.startsWith('/api/demonstrations?') && read.includes('today=true')).at(-1);
  assert(todayRead && todayRead.includes('city=Helsinki') && !/date_start|in_past|parent_id/.test(todayRead));
  assert.equal((todayDocument.html.match(/rel="canonical"/g) ?? []).length, 1);
  assert.equal((await detailPage({ path: '/city/not-a-city/tanaan' })).status, 404);
  const todayPage = await detailPage({ path: '/mielenosoitukset-tanaan' });
  assert.equal(todayPage.status, 200);
  // Today's events are in the HTML, so the page paints before the bundle runs.
  const todayApp = withoutElements(todayPage.html, ['script', 'noscript']);
  assert.match(todayApp, /class="[^"]*demo-card[^"]*"/, 'Today results are server-rendered');
  assert.match(todayApp, /Test listing event/);
  assert.match(todayApp, /class="today-context"/);
  assert.doesNotMatch(todayPage.html, /Ladataan mielenosoituksia/, 'Server-rendered today page must not show the loading placeholder');
  assert.doesNotMatch(todayPage.html, /<noscript><article/, 'The no-JavaScript list is not repeated under server-rendered events');
  assert.match(todayDocument.html, /class="[^"]*demo-card[^"]*"/, 'City today results are server-rendered');
  { // Own scope: the today and calendar pages each carry this check.
  // Cards decide their "Tänään" badge by Helsinki's day, the day the API and the
  // browser use, so a host in another time zone renders what the browser hydrates.
  // A separate fixture API serves rows dated the requested day, plus hostile rows
  // under /hostile/, for the escaping checks.
  const helsinkiToday = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki' }).format(new Date());
  const hostileCardText = 'Paha </script><!-- \u2028 \u2029 <b>x</b> & "q" >';
  const cardRows = (date, hostile) => hostile ? [
    { _id: '66fa58601102367d5d5289b1', title: hostileCardText, date, start_time: '12:00', city: '"><img src=x onerror=alert(1)>',
      address: hostileCardText, tags: ['"><img src=x onerror=alert(2)>'], detail_url: 'javascript:alert(3)' },
    { _id: '66fa58601102367d5d5289b2', title: 'Off-site', date, start_time: '12:00', city: 'Helsinki', tags: [], detail_url: 'https://evil.example/x' },
    { _id: '66fa58601102367d5d5289b3', title: 'Protocol-relative', date, start_time: '12:00', city: 'Helsinki', tags: [], detail_url: '//evil.example/y' },
  ] : [
    { _id: '66fa58601102367d5d5289a1', title: 'Päivän tapahtuma 1', date, start_time: '12:00', city: 'Helsinki', tags: [], detail_url: '/demonstration/paivan-1' },
    { _id: '66fa58601102367d5d5289a2', title: 'Päivän tapahtuma 2', date, start_time: '13:00', city: 'Tampere', tags: [], detail_url: '/demonstration/paivan-2' },
  ];
  const cardApi = createServer((req, res) => {
    const url = new URL(req.url, 'http://cards.test');
    const hostile = url.pathname.startsWith('/hostile/');
    const path = url.pathname.replace(/^\/hostile/, '');
    const send = body => { res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' }); res.end(JSON.stringify(body)); };
    const calendarMonth = /^\/api\/calendar\/(\d{4})\/(\d{1,2})$/.exec(path);
    if (calendarMonth) {
      // Every day of the month has events, so the selected day always reads its batch.
      const [year, month] = [Number(calendarMonth[1]), Number(calendarMonth[2])];
      const days = Array.from({ length: new Date(Date.UTC(year, month, 0)).getUTCDate() },
        (_, index) => ({ date: `${year}-${String(month).padStart(2, '0')}-${String(index + 1).padStart(2, '0')}`, count: 2 }));
      return send({ year, month, total: days.length * 2, days });
    }
    if (path === '/api/demonstrations') {
      const date = url.searchParams.get('date_start') || helsinkiToday();
      const results = cardRows(date, hostile);
      return send({ page: 1, per_page: Number(url.searchParams.get('per_page') || 12), total: results.length, total_pages: 1,
        result_start: 1, result_end: results.length, day: helsinkiToday(), results });
    }
    send({});
  });
  await new Promise(resolve => cardApi.listen(0, '127.0.0.1', resolve));
  const cardBase = `http://127.0.0.1:${cardApi.address().port}`;
  const cardPage = (changes = {}, hostile = false) => detailPage({ apiBase: `${cardBase}/api`,
    apiReadBase: `${cardBase}${hostile ? '/hostile' : ''}/api`, ...changes });
  const badges = html => (withoutElements(html, ['script']).match(/today-badge/g) ?? []).length;
  // Render at a fixed instant on a host whose zone is UTC: new Date() and Date.now()
  // both move, as they would on a production host.
  const RealDate = Date;
  const hostZone = process.env.TZ;
  const at = iso => {
    const fixed = RealDate.parse(iso);
    globalThis.Date = class extends RealDate {
      constructor(...args) { if (args.length) super(...args); else super(fixed); }
      static now() { return fixed; }
    };
  };
  const restoreClock = () => {
    globalThis.Date = RealDate;
    if (hostZone === undefined) delete process.env.TZ; else process.env.TZ = hostZone;
  };
  // Inline JSON must not carry raw <, >, &, U+2028 or U+2029, and data links must
  // never become executable or off-site.
  const assertSafeCards = (html, title) => {
    const scripts = [...html.matchAll(/<script type="application\/(?:ld\+)?json"[^>]*>([^]*?)<\/script>/g)].map(match => match[1]);
    assert(scripts.length >= 1);
    for (const text of scripts) assert(!/[<>&\u2028\u2029]/.test(text), `${title}: inline JSON carries no raw <, >, &, U+2028 or U+2029`);
    assert(JSON.stringify(bootstrap(html)).includes(JSON.stringify(hostileCardText).slice(1, -1)), `${title}: the bootstrap parses back to the exact title`);
    for (const [, url] of html.matchAll(/\b(?:href|src)="([^"]*)"/g)) {
      assert(!/^\s*(javascript|data|vbscript):/i.test(url), `${title}: no executable link: ${url}`);
      assert(!url.startsWith('//') && !/^https?:\/\/evil\.example/.test(url), `${title}: no off-site card link: ${url}`);
    }
    const app = withoutElements(html, ['script']);
    assert(!/<img[^>]*onerror|<b>x<\/b>/i.test(app), `${title}: card text is never markup`);
    assert(app.includes('Paha &lt;/script&gt;&lt;!-- '), `${title}: card text is escaped where it is shown`);
  };
  try {
    process.env.TZ = 'UTC';
    for (const [iso, moment] of [['2026-12-11T10:00:00Z', '12:00 Helsinki'], ['2026-12-11T23:30:00Z', '01:30 Helsinki, 12 Dec'],
      ['2026-06-15T22:30:00Z', '01:30 Helsinki, 16 Jun'], ['2026-03-28T22:30:00Z', '00:30 Helsinki, 29 Mar (DST day)']]) {
      at(iso);
      const shifted = await cardPage({ path: '/mielenosoitukset-tanaan' });
      assert.equal(shifted.status, 200);
      assert.equal(badges(shifted.html), 2, `Both of today's cards carry the today badge at ${moment} on a UTC host`);
    }
  } finally { restoreClock(); }
  const hostileToday = await cardPage({ path: '/mielenosoitukset-tanaan' }, true);
  assert.equal(hostileToday.status, 200);
  assertSafeCards(hostileToday.html, 'Today page');
  cardApi.close();
  }

  const unavailableCities = await detailPage({ path: '/cities', apiReadBase: `${apiReadBase}/missing-api` });
  assert.equal(unavailableCities.status, 503);
  assert.equal(bootstrap(unavailableCities.html).cities, null);
  assert.equal(unavailableCities.headers['X-Robots-Tag'], 'noindex, follow');
  console.log('PASS: city directory coalescing/public projection, today locked filters, canonical/head/structured data and invalid-city404');
  const monthReads = localReads.filter(read => read === '/api/calendar/2028/2').length;
  const calendarPages = await Promise.all(Array.from({ length: 8 }, () => detailPage({ path: '/calendar/2028/2/' })));
  assert.equal(localReads.filter(read => read === '/api/calendar/2028/2').length, monthReads + 1);
  const month = calendarPages[0];
  assert.equal(month.status, 200);
  assert.equal(bootstrap(month.html).calendar.day, 29);
  assert.match(month.html, /<link rel="canonical" href="https:\/\/example.test\/calendar\/2028\/2\/">/);
  assert.match(month.html, /"@type":"CollectionPage"/);
  // The month and the selected day's events are in the HTML, so the agenda does not push the page later.
  const monthApp = withoutElements(month.html, ['script', 'noscript']);
  assert.match(monthApp, /helmikuu 2028/);
  assert.doesNotMatch(month.html, /<noscript>[^]*?(month-calendar|Selected calendar event)[^]*?<\/noscript>/, 'A server-rendered month carries no fallback copy of itself');
  assert.match(monthApp, /class="month-calendar"/, 'The month calendar is server-rendered');
  assert.match(monthApp, /class="month-calendar-grid"/);
  assert.match(monthApp, /Selected calendar event/, 'The selected day of a plain month view is server-rendered');
  assert.doesNotMatch(monthApp, /Ladataan kalenteria|Ladataan mielenosoituksia/);
  assert.equal(bootstrap(month.html).calendar.events.results[0].date, '2028-02-29');
  const leapSelection = await detailPage({ path: '/calendar/2028/2/', search: '?day=29&page=2' });
  assert.equal(bootstrap(leapSelection.html).calendar.day, 29);
  assert.equal(bootstrap(leapSelection.html).calendar.page, 2);
  assert.equal(bootstrap(leapSelection.html).calendar.events.results[0].date, '2028-02-29');
  assert.doesNotMatch(leapSelection.html, /<noscript>[^]*?Selected calendar event[^]*?<\/noscript>/);
  assert.match(withoutElements(leapSelection.html, ['noscript']), /id="calendar-agenda"[^]*Selected calendar event/, 'A day link renders its agenda on the server');
  assert.match(leapSelection.html, /href="\/calendar\/2028\/2\/\?day=29#calendar-agenda"/, 'The server-rendered agenda links back to its first page');
  assert.match(leapSelection.html, /noindex, follow/);
  assert.equal((await detailPage({ path: '/calendar/2028/2', search: '?day=29' })).redirect, '/calendar/2028/2/?day=29');
  { // Own scope: the today and calendar pages each carry this check.
  // Cards decide their "Tänään" badge by Helsinki's day, the day the API and the
  // browser use, so a host in another time zone renders what the browser hydrates.
  // A separate fixture API serves rows dated the requested day, plus hostile rows
  // under /hostile/, for the escaping checks.
  const helsinkiToday = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki' }).format(new Date());
  const hostileCardText = 'Paha </script><!-- \u2028 \u2029 <b>x</b> & "q" >';
  const cardRows = (date, hostile) => hostile ? [
    { _id: '66fa58601102367d5d5289b1', title: hostileCardText, date, start_time: '12:00', city: '"><img src=x onerror=alert(1)>',
      address: hostileCardText, tags: ['"><img src=x onerror=alert(2)>'], detail_url: 'javascript:alert(3)' },
    { _id: '66fa58601102367d5d5289b2', title: 'Off-site', date, start_time: '12:00', city: 'Helsinki', tags: [], detail_url: 'https://evil.example/x' },
    { _id: '66fa58601102367d5d5289b3', title: 'Protocol-relative', date, start_time: '12:00', city: 'Helsinki', tags: [], detail_url: '//evil.example/y' },
  ] : [
    { _id: '66fa58601102367d5d5289a1', title: 'Päivän tapahtuma 1', date, start_time: '12:00', city: 'Helsinki', tags: [], detail_url: '/demonstration/paivan-1' },
    { _id: '66fa58601102367d5d5289a2', title: 'Päivän tapahtuma 2', date, start_time: '13:00', city: 'Tampere', tags: [], detail_url: '/demonstration/paivan-2' },
  ];
  const cardApi = createServer((req, res) => {
    const url = new URL(req.url, 'http://cards.test');
    const hostile = url.pathname.startsWith('/hostile/');
    const path = url.pathname.replace(/^\/hostile/, '');
    const send = body => { res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' }); res.end(JSON.stringify(body)); };
    const calendarMonth = /^\/api\/calendar\/(\d{4})\/(\d{1,2})$/.exec(path);
    if (calendarMonth) {
      // Every day of the month has events, so the selected day always reads its batch.
      const [year, month] = [Number(calendarMonth[1]), Number(calendarMonth[2])];
      const days = Array.from({ length: new Date(Date.UTC(year, month, 0)).getUTCDate() },
        (_, index) => ({ date: `${year}-${String(month).padStart(2, '0')}-${String(index + 1).padStart(2, '0')}`, count: 2 }));
      return send({ year, month, total: days.length * 2, days });
    }
    if (path === '/api/demonstrations') {
      const date = url.searchParams.get('date_start') || helsinkiToday();
      const results = cardRows(date, hostile);
      return send({ page: 1, per_page: Number(url.searchParams.get('per_page') || 12), total: results.length, total_pages: 1,
        result_start: 1, result_end: results.length, day: helsinkiToday(), results });
    }
    send({});
  });
  await new Promise(resolve => cardApi.listen(0, '127.0.0.1', resolve));
  const cardBase = `http://127.0.0.1:${cardApi.address().port}`;
  const cardPage = (changes = {}, hostile = false) => detailPage({ apiBase: `${cardBase}/api`,
    apiReadBase: `${cardBase}${hostile ? '/hostile' : ''}/api`, ...changes });
  const badges = html => (withoutElements(html, ['script']).match(/today-badge/g) ?? []).length;
  // Render at a fixed instant on a host whose zone is UTC: new Date() and Date.now()
  // both move, as they would on a production host.
  const RealDate = Date;
  const hostZone = process.env.TZ;
  const at = iso => {
    const fixed = RealDate.parse(iso);
    globalThis.Date = class extends RealDate {
      constructor(...args) { if (args.length) super(...args); else super(fixed); }
      static now() { return fixed; }
    };
  };
  const restoreClock = () => {
    globalThis.Date = RealDate;
    if (hostZone === undefined) delete process.env.TZ; else process.env.TZ = hostZone;
  };
  // Inline JSON must not carry raw <, >, &, U+2028 or U+2029, and data links must
  // never become executable or off-site.
  const assertSafeCards = (html, title) => {
    const scripts = [...html.matchAll(/<script type="application\/(?:ld\+)?json"[^>]*>([^]*?)<\/script>/g)].map(match => match[1]);
    assert(scripts.length >= 1);
    for (const text of scripts) assert(!/[<>&\u2028\u2029]/.test(text), `${title}: inline JSON carries no raw <, >, &, U+2028 or U+2029`);
    assert(JSON.stringify(bootstrap(html)).includes(JSON.stringify(hostileCardText).slice(1, -1)), `${title}: the bootstrap parses back to the exact title`);
    for (const [, url] of html.matchAll(/\b(?:href|src)="([^"]*)"/g)) {
      assert(!/^\s*(javascript|data|vbscript):/i.test(url), `${title}: no executable link: ${url}`);
      assert(!url.startsWith('//') && !/^https?:\/\/evil\.example/.test(url), `${title}: no off-site card link: ${url}`);
    }
    const app = withoutElements(html, ['script']);
    assert(!/<img[^>]*onerror|<b>x<\/b>/i.test(app), `${title}: card text is never markup`);
    assert(app.includes('Paha &lt;/script&gt;&lt;!-- '), `${title}: card text is escaped where it is shown`);
  };
  try {
    process.env.TZ = 'UTC';
    for (const [iso, moment] of [['2026-12-11T10:00:00Z', '12:00 Helsinki'], ['2026-12-11T23:30:00Z', '01:30 Helsinki, 12 Dec'],
      ['2026-11-30T22:30:00Z', '00:30 Helsinki, 1 Dec (new month)'], ['2026-03-28T22:30:00Z', '00:30 Helsinki, 29 Mar (DST day)']]) {
      at(iso);
      const shifted = await cardPage({ path: '/calendar/' });
      assert.equal(shifted.status, 200);
      assert.equal(bootstrap(shifted.html).calendar.events.results[0].date, helsinkiToday());
      assert.equal(badges(shifted.html), 2, `Today's agenda carries the today badge at ${moment} on a UTC host`);
    }
    at('2026-12-11T23:30:00Z');
    const yesterday = await cardPage({ path: '/calendar/2026/12/', search: '?day=11' });
    assert.equal(bootstrap(yesterday.html).calendar.events.results[0].date, '2026-12-11');
    assert.equal(badges(yesterday.html), 0, 'Yesterday (Helsinki) carries no today badge at 01:30 on a UTC host');
  } finally { restoreClock(); }
  const hostileMonth = await cardPage({ path: '/calendar/' }, true);
  assert.equal(hostileMonth.status, 200);
  assertSafeCards(hostileMonth.html, 'Calendar agenda');
  cardApi.close();
  }

  for (const path of ['/calendar/2028/13/', '/calendar/1999/12/', '/city/not-a-city/calendar/']) assert.equal((await detailPage({ path })).status, 404);
  const annual = await detailPage({ path:'/calendar/2028/' });
  assert.equal(annual.status,200);
  assert.equal(bootstrap(annual.html).calendar.data.total,3);
  assert.match(annual.html, /1 mielenosoitus(?=[<\s])/);
  assert.doesNotMatch(annual.html, /(?<!\d)1 mielenosoitusta/);
  assert.match(annual.html, /2 mielenosoitusta/);
  assert.equal(bootstrap(annual.html).route.name,'calendar-year');
  assert.match(annual.html,/rel="canonical" href="https:\/\/example.test\/calendar\/2028\/"/);
  const cityAnnual = await detailPage({ path:'/city/helsinki/calendar/2028/' });
  assert.equal(bootstrap(cityAnnual.html).calendar.data.total,2);
  assert.equal(bootstrap(cityAnnual.html).calendar.city,'helsinki');
  assert.match(cityAnnual.html,/href="\/city\/helsinki\/calendar\/2028\/2\/"/);
  const cityMonth = await detailPage({ path:'/city/helsinki/calendar/2028/2/', search:'?day=29' });
  assert.equal(cityMonth.status,200);
  assert(bootstrap(cityMonth.html).calendar.events);
  assert(localReads.some(read=>read.startsWith('/api/demonstrations?') && read.includes('date_start=2028-02-29') && read.includes('city=Helsinki')));
  assert.equal((await detailPage({ path:'/calendar/2028/',search:'?city=Helsinki' })).redirect,'/city/helsinki/calendar/2028/');
  assert.equal((await detailPage({ path:'/city/helsinki/calendar/2028/',search:'?city=' })).redirect,'/calendar/2028/');
  assert.equal((await detailPage({ path:'/city/HELSINKI/calendar/2028/' })).redirect,'/city/helsinki/calendar/2028/');
  const unavailableCalendar = await detailPage({ path: '/calendar/2028/2/', apiReadBase: `${apiReadBase}/missing-api` });
  assert.equal(unavailableCalendar.status, 503);
  assert.equal(unavailableCalendar.headers['X-Robots-Tag'], 'noindex, follow');
  console.log('PASS: calendar year/month/city scopes, cache/coalescing, leap day, canonical/no-JS/metadata, query preservation, native area form redirects and failed-read503');
  const beforeOrganizations = localReads.filter(read => read.startsWith('/api/organizations/')).length;
  const organizationPages = await Promise.all(Array.from({ length: 8 }, () => detailPage({ path: `/organization/${organizationId}` })));
  await detailPage({ path: `/organization/${organizationId}` });
  assert.equal(localReads.filter(read => read.startsWith('/api/organizations/')).length, beforeOrganizations + 1);
  assert(organizationPages.every(result => result.status === 200 && bootstrap(result.html).organization.listing.page));
  assert(!organizationPages[0].html.includes('private@example.test'));
  assert(!organizationPages[0].html.includes('private-user'));
  assert.match(organizationPages[0].html, /"@type":"Organization"/);
  const [orgAlice, orgBob] = await Promise.all(['alice', 'bob'].map(name => detailPage({
    path: `/organization/${organizationId}`, cookie: `session=${name}`,
  })));
  assert.equal(bootstrap(orgAlice.html).session.organization.following, true);
  assert.equal(bootstrap(orgBob.html).session.organization.following, false);
  assert.equal(bootstrap(organizationPages[0].html).session.organization, undefined);
  const restricted = await detailPage({ path: `/organization/${organizationId}`,
    search: '?organization_id=foreign&parent_id=foreign&in_past=true&max_days_till=1' });
  assert(restricted.status === 200);
  const scopedRead = localReads.filter(read => read.startsWith('/api/demonstrations?') && read.includes(`organization_id=${organizationId}`)).at(-1);
  assert(scopedRead && !/parent_id|in_past|max_days_till/.test(scopedRead));
  const missingOrg = await detailPage({ path: '/organization/66fa58601102367d5d528098' });
  assert.equal(missingOrg.status, 302); assert.equal(missingOrg.redirect, '/');
  const fill = await detailPage({ path: `/organization/${organizationId}/fill` });
  assert.equal(fill.status, 200);
  const fillBody = fill.html.split('<body>')[1].split('<script type="application/json"')[0];
  for (const text of ['Test Organization', `action="/organization/${organizationId}/save_suggestion"`, 'method="post"',
    'name="logo"', 'Lisää alusta', 'Nykyiset tiedot', 'Tallenna ehdotus']) assert(fillBody.includes(text), text);
  assert(!fillBody.includes('value="None"') && !fillBody.includes('org-fill-label'));
  assert.match(fill.html, /<meta name="robots" content="noindex, follow" \/>/);
  const missingFill = await detailPage({ path: '/organization/66fa58601102367d5d528098/fill' });
  assert.equal(missingFill.status, 302); assert.equal(missingFill.redirect, '/');
  const suggestion = await detailPage({ path: `/suggest_change/${detailId}` });
  assert.equal(suggestion.status, 200);
  const suggestionBody = suggestion.html.split('<body>')[1].split('<script type="application/json"')[0];
  for (const name of ['title', 'date', 'start_time', 'end_time', 'city', 'address', 'facebook', 'tags', 'route',
    'organizers', 'description_markdown', 'reporter_email', 'reporter_comment']) {
    assert(suggestionBody.includes(`name="${name}"`), `SSR form field ${name}`);
  }
  for (const text of [`action="/suggest_change/${detailId}"`, 'method="post"', 'Alkuperäinen &lt;otsikko&gt;',
    'Tori, Katu, Tori', 'Järjestö (public@example.test, https://example.test)\nToinen', '**Tärkeä** lisätieto.',
    'detail-button--primary', 'detail-button--danger', 'form="suggest-change-cancel"', 'Esikatselu']) {
    assert(suggestionBody.includes(text), text);
  }
  assert.match(suggestion.html, /<meta name="robots" content="noindex, follow" \/>/);
  assert.match(suggestion.html, /public-detail\.css/);
  assert(!suggestionBody.includes('<script>alert(1)</script>'));
  assert(!suggestionBody.includes('value="None"') && !suggestionBody.includes('value="null"'));
  assert(!suggestionBody.includes('<noscript>'), 'The SSR form itself works without JavaScript');
  const cancelForm = suggestionBody.match(/<form id="suggest-change-cancel"[^>]*><\/form>/)?.[0];
  assert(cancelForm?.includes('method="get"') && cancelForm.includes(`action="/demonstration/${detailId}"`));
  assert.equal(bootstrap(suggestion.html).suggestionDemo.fields.end_time, '');
  assert.equal((await detailPage({ path: `/suggest_change/${detailId}`, headOnly: true })).status, 200);
  assert.equal((await detailPage({ path: `/suggest_change/${detailId.toUpperCase()}` })).status, 200);
  const redactedSuggestion = await detailPage({ path: '/suggest_change/66fa58601102367d5d528094' });
  assert.equal(redactedSuggestion.status, 200);
  assert.equal(bootstrap(redactedSuggestion.html).suggestionDemo.fields.organizers, '');
  assert.equal(bootstrap(redactedSuggestion.html).suggestionDemo.organizersCurrent, 'Public organizer');
  const missingSuggestion = await detailPage({ path: '/suggest_change/66fa58601102367d5d528090' });
  assert.equal(missingSuggestion.status, 302); assert.equal(missingSuggestion.redirect, '/');
  const aliasSuggestion = await detailPage({ path: '/suggest_change/66fa58601102367d5d528095' });
  assert.equal(aliasSuggestion.status, 302); assert.equal(aliasSuggestion.redirect, '/', 'Unlike detail pages, suggestions require the exact stored id');
  for (const id of ['66fa58601102367d5d528091', '66fa58601102367d5d528092']) {
    const failed = await detailPage({ path: `/suggest_change/${id}` });
    assert.equal(failed.status, 503); assert.equal(failed.headers['Retry-After'], '30');
  }
  const suggestionStarted = performance.now();
  assert.equal((await detailPage({ path: '/suggest_change/66fa58601102367d5d528093' })).status, 503);
  assert(performance.now() - suggestionStarted < 2500, 'Suggestion API timeout is bounded');
  const suggestionReads = localReads.length;
  for (const path of ['/suggest_change/no-id', `/suggest_change/${detailId}/`, `/suggest_change/${detailId}/extra`]) {
    assert.equal((await detailPage({ path })).status, 404);
  }
  assert.equal(localReads.length, suggestionReads, 'Only exact suggestion routes query Go');
  const apacheRouting = readFileSync(`${root}/deploy/apache/react-ssr-routing.conf`, 'utf8');
  // Only the event beacon POST goes to Go; pageviews, vitals and other methods stay in Flask.
  assert(apacheRouting.includes('RewriteCond %{REQUEST_METHOD} "^POST$"\nRewriteRule "^/api/analytics/event$" "http://127.0.0.1:8091/api/analytics/event" [P,L]'));
  assert.equal(apacheRouting.match(/\/api\/analytics\//g).length, 2, 'No other analytics path is routed');
  assert(apacheRouting.includes('RewriteCond %{REQUEST_METHOD} "^(GET|HEAD)$"\nRewriteRule "^/suggest_change/[a-fA-F0-9]{24}$"'));
  console.log('PASS: suggestion SSR fields, Markdown, privacy-safe prefills, no-JS POST, cancel, bootstrap, noindex and failures');

  // Organizer cancellation link: the Go read decides the state, the form posts to Flask.
  const cancelFetch = globalThis.fetch;
  const cancelToken = 'abcDEF123_-abcDEF123_-abcDEF123_-abcDEF123_-xyz';
  const cancelReads = [];
  let cancelReply = { status: 200, body: { state: 'ready', demo: { title: 'Marssi <b>', date: '01.12.2026', city: 'Turku', cancelled: false },
    can_cancel_directly: true } };
  globalThis.fetch = async (url, options) => {
    if (!String(url).startsWith(`${apiReadBase}/cancellation-links/`)) return cancelFetch(url, options);
    cancelReads.push(String(url));
    assert.equal(options?.headers?.Cookie, undefined, 'The session cookie never reaches the token read');
    return new Response(JSON.stringify(cancelReply.body), { status: cancelReply.status });
  };
  try {
    const direct = await detailPage({ path: `/cancel_demonstration/${cancelToken}` });
    assert.equal(direct.status, 200);
    assert.equal(cancelReads.at(-1), `${apiReadBase}/cancellation-links/${cancelToken}`);
    const directBody = direct.html.split('<body>')[1].split('<script type="application/json"')[0];
    for (const text of ['Mielenosoituksen peruminen', 'Marssi &lt;b&gt;', '01.12.2026', 'Turku', 'Tämä on virallinen järjestäjälinkki.',
      `action="/cancel_demonstration/${cancelToken}"`, 'method="post"', 'name="reason"', 'detail-button--danger', 'Peruuta mielenosoitus']) {
      assert(directBody.includes(text), text);
    }
    assert(!directBody.includes('Marssi <b>') && !directBody.includes('<noscript>'));
    assert.match(direct.html, /<meta name="robots" content="noindex, nofollow" \/>/);
    assert(!/rel="canonical"/.test(direct.html), 'A bearer link has no canonical URL');
    assert.equal(direct.headers?.['x-robots-tag'] ?? direct.headers?.['X-Robots-Tag'], 'noindex, nofollow');
    assert.equal(bootstrap(direct.html).cancelLink.canCancelDirectly, true);
    cancelReply = { status: 200, body: { state: 'ready', demo: { title: 'Marssi', date: '01.12.2026', city: 'Turku', cancelled: false } } };
    const requestOnly = (await detailPage({ path: `/cancel_demonstration/${cancelToken}` })).html;
    assert(requestOnly.includes('Tämä linkki lähettää pyynnön ylläpidolle.') && requestOnly.includes('Lähetä peruutuspyyntö')
      && requestOnly.includes('detail-button--primary'));
    cancelReply = { status: 200, body: { state: 'ready', demo: { title: 'Marssi', date: '', city: '', cancelled: true } } };
    const cancelled = (await detailPage({ path: `/cancel_demonstration/${cancelToken}` })).html;
    assert(cancelled.includes('Mielenosoitus on jo merkitty perutuksi.') && !cancelled.includes('name="reason"'));
    cancelReply = { status: 200, body: { state: 'ready', demo: { title: 'Marssi', date: '', city: '', cancelled: false }, cancellation_pending: true } };
    const pending = (await detailPage({ path: `/cancel_demonstration/${cancelToken}` })).html;
    assert(pending.includes('Peruutuspyyntö on jo lähetetty ylläpidolle.') && !pending.includes('name="reason"'));
    for (const [state, text] of [['invalid', 'Peruutuslinkkiä ei tunnistettu.'], ['expired', 'Peruutuslinkki on vanhentunut.'],
      ['used', 'Peruutuslinkki on jo käytetty.'], ['missing-demonstration', 'Mielenosoitusta ei löytynyt.']]) {
      cancelReply = { status: 200, body: { state } };
      const stateHtml = await detailPage({ path: `/cancel_demonstration/${cancelToken}` });
      assert.equal(stateHtml.status, 200);
      assert(stateHtml.html.includes(text) && !stateHtml.html.includes('name="reason"'), state);
    }
    cancelReply = { status: 200, body: { state: 'ready', demo: { title: 7 } } };
    assert.equal((await detailPage({ path: `/cancel_demonstration/${cancelToken}` })).status, 503, 'Malformed reply is unavailable');
    cancelReply = { status: 503, body: {} };
    assert.equal((await detailPage({ path: `/cancel_demonstration/${cancelToken}` })).status, 503, 'A failed read is not a bad link');
    assert.equal((await detailPage({ path: `/cancel_demonstration/${cancelToken}`, headOnly: true })).status, 503);
    const cancelReadCount = cancelReads.length;
    for (const path of ['/cancel_demonstration/', `/cancel_demonstration/${cancelToken}/`, '/cancel_demonstration/a%20b', `/cancel_demonstration/${'a'.repeat(129)}`]) {
      assert.equal((await detailPage({ path })).status, 404, path);
    }
    assert.equal(cancelReads.length, cancelReadCount, 'Only well-formed token paths query Go');
  } finally {
    globalThis.fetch = cancelFetch;
  }
  assert(apacheRouting.includes('RewriteCond %{REQUEST_METHOD} "^(GET|HEAD)$"\nRewriteRule "^/cancel_demonstration/[A-Za-z0-9_-]{1,128}$" "http://127.0.0.1:8090$0" [P,L]'));
  console.log('PASS: cancellation link states, escaping, noindex, Flask POST form and failures');

  // Campaign volunteer confirmation: the page reads nothing and writes nothing on GET; the button posts to Go.
  const volunteerToken = 'abcDEF123_-abcDEF123_-';
  const volunteerFetch = globalThis.fetch;
  let volunteerRequests = 0;
  globalThis.fetch = async (url, options) => {
    if (String(url).includes('/campaign-volunteers/')) { volunteerRequests++; throw new Error('The page must not call the confirm route on GET'); }
    return volunteerFetch(url, options);
  };
  try {
    const confirm = await detailPage({ path: `/kampanja/confirm/${volunteerToken}` });
    assert.equal(confirm.status, 200);
    const confirmBody = confirm.html.split('<body>')[1].split('<script type="application/json"')[0];
    for (const text of ['Vahvista ilmoittautuminen', 'Vahvista sähköpostiosoitteesi painamalla painiketta']) assert(confirmBody.includes(text), text);
    assert(/<button[^>]*type="button"/.test(confirmBody) && !confirmBody.includes('<form'), 'A button, no GET-submitted form');
    assert(!confirmBody.includes('Ilmoittautumisesi on vahvistettu'), 'A GET never claims the signup was confirmed');
    assert.match(confirm.html, /<meta name="robots" content="noindex, nofollow" \/>/);
    assert(!/rel="canonical"/.test(confirm.html), 'A bearer link has no canonical URL');
    const confirmHeaders = Object.fromEntries(Object.entries(confirm.headers ?? {}).map(([key, value]) => [key.toLowerCase(), value]));
    assert.equal(confirmHeaders['x-robots-tag'], 'noindex, nofollow');
    assert.equal(confirmHeaders['cache-control'], 'private, no-store');
    assert.equal(confirmHeaders['referrer-policy'], 'no-referrer');
    assert.equal(volunteerRequests, 0, 'Rendering the page made no confirm request');
    for (const path of ['/kampanja/confirm/', `/kampanja/confirm/${volunteerToken}/`, '/kampanja/confirm/a%20b', `/kampanja/confirm/${'a'.repeat(129)}`]) {
      assert.equal((await detailPage({ path })).status, 404, path);
    }
  } finally {
    globalThis.fetch = volunteerFetch;
  }
  // Routed since 21 November 2026: GET/HEAD of the page to the app host, only POST of the confirm route to Go.
  assert(/^RewriteCond %\{REQUEST_METHOD\} "\^\(GET\|HEAD\)\$"\nRewriteRule "\^\/kampanja\/confirm\/\[A-Za-z0-9_-\]\{1,128\}\$" "http:\/\/127\.0\.0\.1:8090\$0" \[P,L\]$/m.test(apacheRouting), 'The volunteer confirm page routes GET/HEAD to the app host');
  assert(/^RewriteCond %\{REQUEST_METHOD\} "\^POST\$"\nRewriteRule "\^\/api\/campaign-volunteers\/confirm\$" "http:\/\/127\.0\.0\.1:8091\$0" \[P,L\]$/m.test(apacheRouting), 'Only POST of the volunteer confirm route goes to Go');
  console.log('PASS: volunteer confirmation page is read-only, noindex, no referrer, and routed');

  // E-mail confirmation: same shape, signed token in the path, nothing read or written on GET.
  const emailToken = 'aaaaaaaa.bbbbbbbb.cccccccc';
  const emailFetch = globalThis.fetch;
  let emailRequests = 0;
  globalThis.fetch = async (url, options) => {
    if (String(url).includes('/account/confirm-email')) { emailRequests++; throw new Error('The page must not call the confirm route on GET'); }
    return emailFetch(url, options);
  };
  try {
    const confirm = await detailPage({ path: `/users/auth/confirm_email/${emailToken}` });
    assert.equal(confirm.status, 200);
    const confirmBody = confirm.html.split('<body>')[1].split('<script type="application/json"')[0];
    for (const text of ['Vahvista sähköpostiosoite', 'painamalla painiketta']) assert(confirmBody.includes(text), text);
    assert(/<button[^>]*type="button"/.test(confirmBody) && !confirmBody.includes('<form'), 'A button, no GET-submitted form');
    assert(!confirmBody.includes('on vahvistettu. Voit nyt'), 'A GET never claims the address was confirmed');
    assert.match(confirm.html, /<meta name="robots" content="noindex, nofollow" \/>/);
    assert(!/rel="canonical"/.test(confirm.html));
    const emailHeaders = Object.fromEntries(Object.entries(confirm.headers ?? {}).map(([key, value]) => [key.toLowerCase(), value]));
    assert.equal(emailHeaders['x-robots-tag'], 'noindex, nofollow');
    assert.equal(emailHeaders['cache-control'], 'private, no-store');
    assert.equal(emailHeaders['referrer-policy'], 'no-referrer');
    assert.equal(emailRequests, 0, 'Rendering the page made no confirm request');
    for (const path of ['/users/auth/confirm_email/', '/users/auth/confirm_email/a%20b', `/users/auth/confirm_email/${'a'.repeat(3101)}`, `/users/auth/confirm_email/${emailToken}/`]) {
      assert.equal((await detailPage({ path })).status, 404, path);
    }
  } finally {
    globalThis.fetch = emailFetch;
  }
  assert(/^RewriteCond %\{REQUEST_METHOD\} "\^\(GET\|HEAD\)\$"\nRewriteRule "\^\/users\/auth\/confirm_email\/\[A-Za-z0-9_.-\]\{5,3100\}\$" "http:\/\/127\.0\.0\.1:8090\$0" \[P,L\]$/m.test(apacheRouting), 'The e-mail confirm page routes GET/HEAD to the app host');
  assert(/^RewriteCond %\{REQUEST_METHOD\} "\^POST\$"\nRewriteRule "\^\/api\/account\/confirm-email\$" "http:\/\/127\.0\.0\.1:8091\$0" \[P,L\]$/m.test(apacheRouting), 'Only POST of the e-mail confirm route goes to Go');
  console.log('PASS: e-mail confirmation page is read-only, noindex, no referrer, and routed');

  // Organization invitation: the shell is rendered, the invitation is read in the browser, nothing joins on GET.
  const inviteOrg = 'abcdefabcdefabcdefabcdef';
  const inviteFetch = globalThis.fetch;
  let inviteRequests = 0;
  globalThis.fetch = async (url, options) => {
    if (String(url).includes('/invitation')) { inviteRequests++; throw new Error('The page must not call the invitation routes on GET'); }
    return inviteFetch(url, options);
  };
  try {
    const invite = await detailPage({ path: '/users/orgs/accept_invite', search: `?organization_id=${inviteOrg}` });
    assert.equal(invite.status, 200);
    const inviteBody = invite.html.split('<body>')[1].split('<script type="application/json"')[0];
    for (const text of ['Liity organisaatioon', 'Ladataan kutsua']) assert(inviteBody.includes(text), text);
    assert(!inviteBody.includes('<form') && !inviteBody.includes('Liityit organisaatioon'), 'No form, and a GET never claims a join');
    assert.match(invite.html, /<meta name="robots" content="noindex, nofollow" \/>/);
    assert(!/rel="canonical"/.test(invite.html));
    const inviteHeaders = Object.fromEntries(Object.entries(invite.headers ?? {}).map(([key, value]) => [key.toLowerCase(), value]));
    assert.equal(inviteHeaders['x-robots-tag'], 'noindex, nofollow');
    assert.equal(inviteHeaders['cache-control'], 'private, no-store');
    assert.equal(inviteHeaders['referrer-policy'], 'no-referrer');
    assert.equal(bootstrap(invite.html).orgInvite.organizationId, inviteOrg);
    const noId = await detailPage({ path: '/users/orgs/accept_invite' });
    assert(noId.html.includes('Organisaation tunnus puuttuu.') && bootstrap(noId.html).orgInvite.organizationId === null);
    const badId = await detailPage({ path: '/users/orgs/accept_invite', search: '?organization_id=%3Cscript%3E' });
    assert(badId.html.includes('Organisaatiota ei löytynyt.') && !badId.html.includes('<script>alert'));
    assert.equal(inviteRequests, 0, 'Rendering the page made no invitation request');
    assert.equal((await detailPage({ path: '/users/orgs/accept_invite/' })).status, 404);
  } finally {
    globalThis.fetch = inviteFetch;
  }
  // Routed since 21 November 2026: GET/HEAD of the page to the app host; the invitation API to Go.
  assert(/^RewriteCond %\{REQUEST_METHOD\} "\^\(GET\|HEAD\)\$"\nRewriteRule "\^\/users\/orgs\/accept_invite\$" "http:\/\/127\.0\.0\.1:8090\$0" \[P,L\]$/m.test(apacheRouting), 'The invitation page routes GET/HEAD to the app host');
  assert(apacheRouting.includes('RewriteRule "^/api/organizations/[0-9a-f]{24}/invitation(/accept)?$" "http://127.0.0.1:8091$0" [P,L]'));
  assert(!/^RewriteRule .*accept_invite\//m.test(apacheRouting), 'POST /users/orgs/accept_invite/<id> stays in Flask');
  console.log('PASS: invitation page renders a shell only, noindex, no referrer, and routed');

  // Developer panel: the shell is server-rendered, the data is read in the browser from Go.
  const developerAppId = 'a'.repeat(24);
  for (const [path, next] of [['/developer', '%2Fdeveloper'], [`/developer/apps/${developerAppId}`, `%2Fdeveloper%2Fapps%2F${developerAppId}`]]) {
    const anonymous = await detailPage({ path });
    assert.equal(anonymous.status, 200, path);
    const body = anonymous.html.split('<body>')[1].split('<script type="application/json"')[0];
    for (const text of ['Kehittäjäpaneeli', 'Kirjaudu sisään', `/users/auth/login?next=${next}`]) assert(body.includes(text), `${path}: ${text}`);
    assert(!body.includes('Client ID'), 'The anonymous shell holds no account data');
    assert.match(anonymous.html, /<meta name="robots" content="noindex, nofollow" \/>/);
    assert(!/rel="canonical"/.test(anonymous.html));
    assert.equal(anonymous.headers?.['Cache-Control'] ?? anonymous.headers?.['cache-control'], 'private, no-store');
  }
  for (const path of ['/developer/apps', `/developer/apps/${developerAppId}/`, '/developer/apps/short', '/developer/request_access', '/developer/docs']) {
    assert.equal((await detailPage({ path })).status, 404, `${path} stays on Flask`);
  }
  assert(apacheRouting.includes('RewriteCond %{REQUEST_METHOD} "^(GET|HEAD)$"\nRewriteRule "^/developer/?$" "http://127.0.0.1:8090$0" [P,L]'));
  assert(apacheRouting.includes('RewriteCond %{REQUEST_METHOD} "^(GET|HEAD)$"\nRewriteRule "^/developer/apps/[a-fA-F0-9]{24}$" "http://127.0.0.1:8090$0" [P,L]'));
  assert(apacheRouting.includes('RewriteRule "^/api/developer/(overview|apps|apps/[a-fA-F0-9]{24}(/(token|rotate))?|tokens|tokens/[A-Za-z0-9_-]{1,128})$" "http://127.0.0.1:8091$0" [P,L]'), 'Developer data and writes reach Go');
  console.log('PASS: developer panel shell, login redirect with next, noindex, unclaimed paths and active routing');

  const statusFetch = globalThis.fetch;
  const healthyStatus = { overall_ok: true, services: [{ name: 'Tietokanta', status: 'ok', message: 'Yhteys kunnossa' }],
    updated_at: '10.11.2026 12:00:00 UTC', latency_ms: 1 };
  let statusReply = healthyStatus;
  let statusMode = 'json';
  const statusReads = [];
  globalThis.fetch = async (url, options) => {
    if (String(url) !== `${apiReadBase}/status`) return statusFetch(url, options);
    statusReads.push(String(url));
    assert.equal(options?.headers?.Cookie, undefined);
    if (statusMode === 'network') throw new Error('private-host secret stack trace');
    if (statusMode === 'timeout') return new Promise((resolve, reject) => {
      options.signal.addEventListener('abort', () => reject(new Error('timeout')), { once: true });
    });
    if (statusMode === '503') return new Response('{}', { status: 503 });
    if (statusMode === 'invalid-json') return new Response('{');
    return new Response(JSON.stringify(statusReply));
  };
  try {
    const servicePage = await detailPage({ path: '/status', search: '?lang=fi&force_reload=1', publicUnavailable: true });
    assert.equal(servicePage.status, 200);
    assert.equal(servicePage.headers['X-Robots-Tag'], 'noindex, follow');
    assert.match(servicePage.html, /<title>Palvelun tila — Mielenosoitukset.fi<\/title>/);
    assert.match(servicePage.html, /name="robots" content="noindex, follow"/);
    assert.match(servicePage.html, /rel="canonical" href="https:\/\/example.test\/status"/);
    const statusBody = servicePage.html.split('id="app"')[1].split('id="app-bootstrap"')[0].replace(/<!-- -->/g, '');
    for (const copy of ['Palvelun tila', 'Tila tarkistetaan aina, kun avaat sivun.', 'Tarkistetut palvelut toimivat', 'Tietokanta', 'Yhteys kunnossa',
      '10.11.2026 12:00:00 UTC', 'Viive 1 ms', 'Välimuistin ja tiedostovaraston tilaa ei tarkisteta.']) {
      assert(statusBody.includes(copy), copy);
    }
    assert(!statusBody.includes('<noscript>'), 'The status content works without JavaScript');
    assert.deepEqual(bootstrap(servicePage.html).serviceStatus, healthyStatus);
    assert.equal((await detailPage({ path: '/status', headOnly: true })).status, 200);
    statusReply = { ...healthyStatus, overall_ok: false,
      services: [{ name: 'Tietokanta', status: 'err', message: 'Ei vastaa' }] };
    const failedProbe = await detailPage({ path: '/status' });
    assert.equal(failedProbe.status, 200);
    assert.match(failedProbe.html, /Jokin tarkistettu palvelu ei vastaa/);
    assert.match(failedProbe.html, /Ei vastaa/);
    // Go adds cache and storage rows only where their checks are configured.
    const cacheRow = { name: 'Välimuisti', status: 'ok', message: 'Yhteys kunnossa' };
    const storageRow = { name: 'Tiedostovarasto', status: 'ok', message: 'Saavutettavissa' };
    for (const [services, note] of [
      [[healthyStatus.services[0], cacheRow, storageRow], null],
      [[healthyStatus.services[0], cacheRow], 'Tiedostovaraston tilaa ei tarkisteta.'],
      [[healthyStatus.services[0], storageRow], 'Välimuistin tilaa ei tarkisteta.']]) {
      statusReply = { ...healthyStatus, services };
      const extended = await detailPage({ path: '/status' });
      const body = extended.html.split('id="app"')[1].split('id="app-bootstrap"')[0].replace(/<!-- -->/g, '');
      assert.deepEqual(bootstrap(extended.html).serviceStatus, statusReply);
      for (const service of services) assert(body.includes(service.name) && body.includes(service.message), service.name);
      assert(!body.includes('Välimuistin ja tiedostovaraston tilaa ei tarkisteta.'));
      if (note) assert(body.includes(note), note);
      else assert(!body.includes('tilaa ei tarkisteta'));
    }
    statusReply = { ...healthyStatus, overall_ok: false,
      services: [healthyStatus.services[0], { ...storageRow, status: 'err', message: 'Ei vastaa' }] };
    assert.match((await detailPage({ path: '/status' })).html, /Jokin tarkistettu palvelu ei vastaa/);
    for (const services of [
      [cacheRow],
      [healthyStatus.services[0], storageRow, cacheRow],
      [healthyStatus.services[0], cacheRow, cacheRow],
      [healthyStatus.services[0], { ...cacheRow, message: 'Saavutettavissa' }],
      [healthyStatus.services[0], { ...storageRow, name: 'Muu' }],
      [healthyStatus.services[0], cacheRow, storageRow, storageRow]]) {
      statusReply = { ...healthyStatus, services };
      assert.equal(bootstrap((await detailPage({ path: '/status' })).html).serviceStatus, null, JSON.stringify(services));
    }
    statusReply = { ...healthyStatus, services: [healthyStatus.services[0], { ...cacheRow, status: 'err', message: 'Ei vastaa' }] };
    assert.equal(bootstrap((await detailPage({ path: '/status' })).html).serviceStatus, null, 'overall_ok must match every row');
    for (const mode of ['503', 'invalid-json', 'network', 'timeout', 'json']) {
      statusMode = mode;
      statusReply = { ...healthyStatus, updated_at: 'private-host secret version', private: 'secret' };
      const started = performance.now();
      const unavailableStatus = await detailPage({ path: '/status', publicUnavailable: true });
      assert.equal(unavailableStatus.status, 200, mode);
      assert.equal(unavailableStatus.headers['X-Robots-Tag'], 'noindex, follow');
      assert.match(unavailableStatus.html, /Palvelun tilaa ei voitu hakea\./);
      assert(!unavailableStatus.html.includes('private-host'));
      assert.equal(bootstrap(unavailableStatus.html).serviceStatus, null);
      assert(performance.now() - started < 3000, 'Status API timeout is bounded');
    }
    const beforeUnknown = statusReads.length;
    for (const path of ['/status/', '/status/extra', '/admin/status']) {
      assert.equal((await detailPage({ path })).status, 404);
    }
    assert.equal(statusReads.length, beforeUnknown);
    assert(apacheRouting.includes('RewriteCond %{REQUEST_METHOD} "^(GET|HEAD)$"\nRewriteRule "^/status$"'));
    console.log('PASS: status SSR data, no-JS content, exact routing, noindex and HTTP 200 on dependency/API failure');
  } finally {
    globalThis.fetch = statusFetch;
  }
  console.log('PASS: organization cache/coalescing, public projection, private scoped sessions, fixed event scope and missing organizations and the fill-in form');
} finally {
  publicApi.closeAllConnections?.();
  localApi.closeAllConnections?.();
  await new Promise(resolve => publicApi.close(resolve));
  await new Promise(resolve => localApi.close(resolve));
  await new Promise(resolve => detailSession.close(resolve));
}

const socketDirectory = mkdtempSync(join(tmpdir(), 'moso-session-'));
const socketPath = join(socketDirectory, 'flask.sock');
let socketReads = 0;
const socketServer = createServer((req, res) => {
  socketReads++;
  assert.equal(req.headers.host, 'mielenosoitukset.fi');
  assert.equal(req.headers['x-forwarded-proto'], 'https');
  if (req.headers.cookie === 'session=alice') assert.equal(req.headers['x-forwarded-for'], '192.0.2.1');
  if (req.headers.cookie === 'session=alice') assert.equal(req.headers['cf-connecting-ip'], '2001:db8::1');
  if (req.headers.cookie === 'session=bob') assert.equal(req.headers['x-forwarded-for'], undefined);
  if (req.url === '/slow') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.write('{'); setTimeout(() => res.end('}'), 2000); return;
  }
  if (req.url === '/aborted') { res.writeHead(200, { 'Content-Type': 'application/json' }); res.write('{'); res.destroy(); return; }
  if (req.url === '/redirect') { res.writeHead(302, { Location: '/api/session' }); res.end(); return; }
  if (req.url === '/invalid') { res.writeHead(200, { 'Content-Type': 'text/html' }); res.end('<html>'); return; }
  if (req.url === '/api/session?translation_join=1' && req.headers.cookie === 'session=translator-candidate') {
    res.writeHead(200, { 'Content-Type': 'application/json', 'Set-Cookie': ['session=updated; Path=/; HttpOnly'] });
    res.end(JSON.stringify({ authenticated: true, translation_join: { joined: false, csrf_token: 't'.repeat(43) } }));
    return;
  }
  res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
  if (req.url === '/oversized') { res.end(JSON.stringify({ authenticated: false, name: 'x'.repeat(70_000) })); return; }
  res.end(JSON.stringify({ authenticated: Boolean(req.headers.cookie), name: req.headers.cookie ?? null,
    locale: 'fi', locales: [{ code: 'fi', name: 'Suomi' }] }));
});
await new Promise(resolve => socketServer.listen(socketPath, resolve));
const socketPage = (changes = {}) => page({ sessionUrl: 'http://mielenosoitukset.fi/api/session',
  origin: 'https://mielenosoitukset.fi', flaskSocketPath: socketPath, ...changes });
try {
  await socketPage({ path: '/not-migrated' });
  assert.equal(socketReads, 0);
  await Promise.all(Array.from({ length: 8 }, () => socketPage()));
  assert.equal(socketReads, 1, 'Socket public configuration is coalesced');
  await socketPage();
  assert.equal(socketReads, 1, 'Socket public configuration is cached');
  const [alice, bob] = await Promise.all([
    socketPage({ cookie: 'session=alice', clientIp: '192.0.2.1', cloudflareIp: '2001:db8::1' }),
    socketPage({ cookie: 'session=bob', clientIp: 'invalid, 192.0.2.2' }),
  ]);
  assert.equal(bootstrap(alice.html).session.name, 'session=alice');
  assert.equal(bootstrap(bob.html).session.name, 'session=bob');
  assert.equal(socketReads, 3, 'Socket private sessions are uncached and isolated');
  assert.equal(bootstrap((await socketPage()).html).session.name, null);
  for (const path of ['/redirect', '/invalid', '/oversized', '/aborted']) {
    const before = socketReads;
    for (let i = 0; i < 2; i++) {
      const result = await socketPage({ sessionUrl: `http://mielenosoitukset.fi${path}` });
      assert.equal(bootstrap(result.html).session.authenticated, false);
    }
    assert.equal(socketReads, before + 2, `${path} failures must not be cached or followed`);
  }
  const started = performance.now();
  await socketPage({ sessionUrl: 'http://mielenosoitukset.fi/slow' });
  assert(performance.now() - started < 1800, 'Socket timeout includes incomplete response bodies');
  const before = socketReads;
  const missing = await socketPage({ flaskSocketPath: join(socketDirectory, 'missing.sock') });
  assert.equal(bootstrap(missing.html).session.siteAnalyticsEnabled, false);
  assert.equal(socketReads, before, 'Cache cannot leak between socket paths');
  const joinPage = { path: '/upcoming/translations/', cookie: 'session=translator-candidate' };
  const joinResponse = await socketPage(joinPage);
  assert.deepEqual(joinResponse.headers['Set-Cookie'], ['session=updated; Path=/; HttpOnly']);
  assert(joinResponse.html.includes(`name="csrf_token" value="${'t'.repeat(43)}"`));
  const joinHead = await socketPage({ ...joinPage, headOnly: true });
  assert.equal(joinHead.headers['Set-Cookie'], undefined);
  assert(!joinHead.html.includes('name="csrf_token"'));
  const guestJoin = await socketPage({ path: joinPage.path });
  assert(!guestJoin.html.includes('name="csrf_token"') && !guestJoin.headers['Set-Cookie']);
  console.log('PASS: Unix socket host/proto, anonymous coalescing/cache, private cookie isolation, bounded body/timeout, aborted/invalid/redirect responses and transport isolation');
} finally {
  socketServer.closeAllConnections();
  await new Promise(resolve => socketServer.close(resolve));
  rmSync(socketDirectory, { recursive: true, force: true });
}

const listener = createServer();
await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve));
const port = listener.address().port;
await new Promise(resolve => listener.close(resolve));
// The spawned host serves a detail page through the real HTTP server: headers,
// the preview redirect and the query flag all have to survive that layer.
let publicAvailable = true;
// The Go API sends no-store on a list answer that may predate the latest change
// (an old copy served while its reload runs); the edge test below flips this.
let listNoStore = false;
const helsinkiToday = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki' }).format(new Date());
const hostApi = createServer((req, res) => {
  const listAnswer = {
    '/api/home': { events: [], recommended: false },
    '/api/demonstrations': { page: 1, per_page: 20, total: 0, total_pages: 1, result_start: 0, result_end: 0, results: [] },
    '/api/cities': { day: helsinkiToday, cities: [] },
    '/api/calendar/2026/12': { year: 2026, month: 12, total: 0, days: [] },
  }[new URL(req.url, 'http://api.test').pathname];
  // A series answer carries the same staleness signal as a list answer.
  if (new URL(req.url, 'http://api.test').pathname === `/api/series/${seriesParent}`) {
    res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': listNoStore ? 'no-cache, no-store' : 'public, max-age=60, s-maxage=300' });
    res.end(JSON.stringify({ id: seriesParent, occurrences: seriesOccurrences }));
    return;
  }
  if (listAnswer) {
    res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': listNoStore ? 'no-store' : 'public, max-age=60, s-maxage=300' });
    res.end(JSON.stringify(listAnswer));
    return;
  }
  if (req.url === '/api/status') {
    res.writeHead(503); res.end('{}'); return;
  }
  if (req.url === '/api/public-status') {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ available: publicAvailable }));
    return;
  }
  if (req.url === '/toggle-lockdown') {
    publicAvailable = false;
    res.end('ok');
    return;
  }
  const identifier = decodeURIComponent(new URL(req.url, 'http://api.test').pathname.split('/').pop() ?? '');
  if (identifier === 'nonpublic') { res.writeHead(404); res.end('{}'); return; }
  res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify({ _id: detailId, title: 'Test event', description: 'Kuvaus',
    slug: identifier, running_number: 4242, date: identifier === 'far-future' ? '2035-01-01' : '2026-12-01',
    start_time: '14:00', end_time: '15:00', cancelled: false, city: 'Helsinki', address: null, preview_image: null }));
});
await new Promise(resolve => hostApi.listen(0, '127.0.0.1', resolve));
const hostSession = createServer((req, res) => {
  res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
  const anonymousSession = req.headers.cookie === 'session=anon-en';
  res.end(JSON.stringify({ authenticated: !anonymousSession, name: anonymousSession ? null : 'Alice', locale: anonymousSession ? 'en' : 'fi',
    locales: [{ code: 'fi', name: 'Suomi' }], site_analytics_enabled: false, matomo_enabled: false }));
});
await new Promise(resolve => hostSession.listen(0, '127.0.0.1', resolve));
const child = spawn(process.execPath, ['frontend/server.mjs'], { cwd: root,
  env: { ...process.env, APP_PORT: String(port),
    SESSION_URL: `http://127.0.0.1:${hostSession.address().port}/api/session`,
    PUBLIC_API_BASE: `http://127.0.0.1:${hostApi.address().port}/api`,
    APP_BUILD_SHA: 'verification-build', FLASK_SOCKET_PATH: '' }, stdio: ['ignore', 'pipe', 'pipe'] });
const get = (path, method = 'GET', headers = {}) => new Promise((resolve, reject) => {
  const req = request({ hostname: '127.0.0.1', port, path, method, headers }, res => {
    let body = ''; res.on('data', value => { body += value; });
    res.on('end', () => resolve({ status: res.statusCode, body, headers: res.headers }));
  });
  req.on('error', reject); req.end();
});
try {
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Host startup timeout')), 10_000);
    child.stdout.on('data', data => { if (String(data).includes('Public app listening')) { clearTimeout(timer); resolve(); } });
    child.once('exit', code => reject(new Error(`Host exited ${code}`)));
  });
  for (const path of ['/app-assets/%', '/app-assets/assets', '/app-assets/%2e%2e/server/render.js']) {
    assert.equal((await get(path)).status, 404, path);
    assert.equal((await get('/health')).status, 200, 'Malformed asset requests must not crash the host');
  }
  assert.equal(JSON.parse((await get('/health')).body).build_sha, 'verification-build');
  const manifest = JSON.parse(readFileSync(`${root}/frontend/dist/client/.vite/manifest.json`));
  const asset = `/app-assets/${manifest['src/app/client.tsx'].file}`;
  assert.equal((await get(asset)).status, 200);
  const head = await get(asset, 'HEAD');
  assert.equal(head.status, 200); assert.equal(head.body, '');
  assert.match(head.headers['cache-control'], /immutable/);
  const detail = await get('/demonstration/may-day-2026');
  assert.equal(detail.status, 200);
  assert.equal(detail.headers['cloudflare-cdn-cache-control'], undefined, 'Edge caching is off by default');
  assert.equal(detail.headers['cache-tag'], 'html,html-events', 'Every page is tagged, so a tag purge reaches it');
  assert.equal(detail.headers['cache-control'], 'no-store');
  for (const path of ['/', '/?page=2', '/?utm_source=a&x=1', '/submit']) {
    const page = await get(path);
    assert.equal(page.headers['cache-tag'], 'html,html-events', path);
    assert.equal(page.headers['cloudflare-cdn-cache-control'], undefined, path);
    assert.equal(page.headers['cache-control'], 'no-store', path);
  }
  // Only a direct loopback POST may empty the host caches; a proxied call looks like an unknown path.
  assert.equal((await get('/internal/cache/clear', 'POST')).status, 200);
  assert.equal(JSON.parse((await get('/internal/cache/clear', 'POST')).body).status, 'success');
  for (const headers of [{ 'X-Forwarded-For': '203.0.113.9' }, { Forwarded: 'for=203.0.113.9' }, { 'CF-Connecting-IP': '203.0.113.9' }]) {
    assert.equal((await get('/internal/cache/clear', 'POST', headers)).status, 404);
  }
  assert.equal((await get('/internal/cache/clear')).status, 404);
  {
    const edgeListener = createServer();
    await new Promise(resolve => edgeListener.listen(0, '127.0.0.1', resolve));
    const edgePort = edgeListener.address().port;
    await new Promise(resolve => edgeListener.close(resolve));
    const edgeChild = spawn(process.execPath, ['frontend/server.mjs'], { cwd: root,
      env: { ...process.env, APP_PORT: String(edgePort), EDGE_HTML_CACHE: 'on', EDGE_HTML_TTL: '45',
        SESSION_URL: `http://127.0.0.1:${hostSession.address().port}/api/session`,
        PUBLIC_API_BASE: `http://127.0.0.1:${hostApi.address().port}/api`,
        APP_BUILD_SHA: 'verification-build', FLASK_SOCKET_PATH: '' }, stdio: ['ignore', 'pipe', 'pipe'] });
    try {
      await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('Edge host startup timeout')), 10_000);
        edgeChild.stdout.on('data', data => { if (String(data).includes('Public app listening')) { clearTimeout(timer); resolve(); } });
        let stderr = '';
        edgeChild.stderr.on('data', data => { stderr += data; });
        edgeChild.once('exit', code => reject(new Error(`Edge host exited ${code}: ${stderr.slice(0, 500)}`)));
      });
      const edgeGet = (path, method = 'GET', headers = {}) => new Promise((resolve, reject) => {
        const req = request({ hostname: '127.0.0.1', port: edgePort, path, method, headers }, res => {
          let body = ''; res.on('data', value => { body += value; });
          res.on('end', () => resolve({ status: res.statusCode, body, headers: res.headers }));
        });
        req.on('error', reject); req.end();
      });
      const anonymous = await edgeGet('/demonstration/may-day-2026');
      assert.equal(anonymous.status, 200);
      assert.match(anonymous.headers['cloudflare-cdn-cache-control'], /^max-age=(4[0-5]|[1-3]?\d)$/);
      assert.equal(anonymous.headers['cache-tag'], `html,html-events,html-demo-${detailId}`);
      assert.equal(anonymous.headers['cache-control'], 'no-store', 'Browsers never store the page');
      assert.equal(anonymous.headers.vary, 'Cookie');
      for (const [method, headers] of [['HEAD', {}], ['GET', { Cookie: 'session=alice' }], ['GET', { Cookie: 'session=anon-en' }],
        ['GET', { DNT: '1' }]]) {
        const response = await edgeGet('/demonstration/may-day-2026', method, headers);
        assert.equal(response.headers['cloudflare-cdn-cache-control'], undefined, `${method} ${JSON.stringify(headers)}`);
        assert.equal(response.headers['cache-tag'], 'html,html-events');
      }
      // An anonymous Flask session still shapes the page (here its English locale).
      const anonymousSession = await edgeGet('/', 'GET', { Cookie: 'session=anon-en' });
      assert.equal(anonymousSession.status, 200);
      assert.equal(anonymousSession.headers['cloudflare-cdn-cache-control'], undefined,
        'A session cookie Flask reports as anonymous is never marked');
      const unknownQuery = await edgeGet('/?x=1');
      assert.equal(unknownQuery.headers['cloudflare-cdn-cache-control'], undefined, 'An unknown query is never marked');
      assert.equal(unknownQuery.headers['cache-tag'], 'html,html-events', 'but it is tagged');
      const analyticsCookie = await edgeGet('/demonstration/may-day-2026', 'GET', { Cookie: '_pk_id.1=abc' });
      assert.match(analyticsCookie.headers['cloudflare-cdn-cache-control'], /^max-age=/, 'Non-session cookies are anonymous');
      assert.equal((await edgeGet('/demonstration/nonpublic', 'GET', { Cookie: 'session=alice' })).headers['cloudflare-cdn-cache-control'], undefined,
        'Redirects are never edge cached');
      assert.equal((await edgeGet('/status')).headers['cloudflare-cdn-cache-control'], undefined);
      // A page built from a list answer the API sent with no-store is never marked,
      // and neither is the next one while the host would otherwise reuse it.
      for (const path of ['/', '/demonstrations', '/cities', '/calendar/2026/12/',
        `/demonstration/${seriesParent}/children?occurrence=occurrence-a`]) {
        assert.equal((await edgeGet('/internal/cache/clear', 'POST')).status, 200, 'Earlier requests may have cached a current answer');
        listNoStore = true;
        for (let attempt = 0; attempt < 2; attempt += 1) {
          const outdated = await edgeGet(path);
          assert.equal(outdated.status, 200, path);
          assert.equal(outdated.headers['cloudflare-cdn-cache-control'], undefined, `${path} built from a no-store answer`);
          assert.equal(outdated.headers['cache-tag'], 'html,html-events', path);
          assert.equal(outdated.headers['cache-control'], 'no-store', path);
        }
        listNoStore = false;
        const current = await edgeGet(path);
        assert.match(current.headers['cloudflare-cdn-cache-control'] ?? '', /^max-age=/, `${path} built from a current answer`);
      }
      console.log('PASS: with EDGE_HTML_CACHE=on the real server marks only anonymous GET pages, keeps no-store for browsers and Vary: Cookie');
      console.log('PASS: pages built from a list or series answer the API sent with no-store are never edge marked or reused');
    } finally {
      edgeChild.kill('SIGTERM');
    }
  }
  // Server-Timing names come from a fixed list and carry durations only.
  const serverTiming = detail.headers['server-timing'];
  assert.match(serverTiming, /(^|, )session;dur=\d+\.\d;desc=shared(,|$)/);
  assert.match(serverTiming, /(^|, )api-detail;dur=\d+\.\d(,|$)/);
  assert.match(serverTiming, /(^|, )render;dur=\d+\.\d, app;dur=\d+\.\d, total;dur=\d+\.\d$/);
  for (const part of serverTiming.split(', ')) {
    assert.match(part, /^(gate|session|api-[a-z]+|fetch-other|render|app|total);dur=\d+\.\d(;desc=(shared|private|"\d+ reads"))?$/, part);
  }
  assert.doesNotMatch(serverTiming, /may-day|127\.0\.0\.1|api\//, 'No identifiers or addresses in Server-Timing');
  assert.match((await get('/demonstration/may-day-2026', 'GET', { Cookie: 'session=alice' })).headers['server-timing'],
    /session;dur=\d+\.\d;desc=private/);
  assert.match((await get('/demonstration/nonpublic', 'GET', { Cookie: 'session=alice' })).headers['server-timing'],
    /total;dur=/, 'Redirects carry Server-Timing too');
  assert.match(detail.body, /<link rel="canonical" href="http:\/\/127\.0\.0\.1:\d+\/demonstration\/may-day-2026">/);
  assert.equal(detail.headers['x-robots-tag'], undefined);
  const farFuture = await get('/demonstration/far-future');
  assert.equal(farFuture.headers['x-robots-tag'], 'noindex, follow', 'The robots header reaches the browser');
  const signedIn = { Cookie: 'session=alice' };
  assert.equal((await get('/demonstration/nonpublic')).status, 404, 'Anonymous visitors keep the 404');
  const preview = await get('/demonstration/nonpublic', 'GET', signedIn);
  assert.equal(preview.status, 302);
  assert.equal(preview.headers.location, '/demonstration/nonpublic?preview=1');
  assert.match(preview.headers['cache-control'], /no-store/);
  assert.equal((await get('/demonstration/nonpublic?preview=1', 'GET', signedIn)).status, 404,
    'The flagged request must not redirect again');
  // A security lockdown must stop public pages, yet keep recovery entry points
  // reachable so the board can sign in and reopen the site.
  await new Promise((resolve, reject) => {
    request(`http://127.0.0.1:${hostApi.address().port}/toggle-lockdown`, res => { res.resume(); res.on('end', resolve); })
      .on('error', reject).end();
  });
  await new Promise(resolve => setTimeout(resolve, 1100));
  const locked = await get('/demonstration/may-day-2026');
  assert.equal(locked.status, 503, 'Locked public page must not be served');
  assert.equal(locked.headers['retry-after'], '60');
  assert.equal(locked.headers['x-robots-tag'], 'noindex');
  assert.match(locked.body, /Palvelu on tilapäisesti suljettu/);
  assert.equal(locked.headers['cache-control'], 'no-store');
  assert.equal((await get('/health')).status, 200, 'Health stays available during a lockdown');
  const statusDuringLockdown = await get('/status?force_reload=1');
  assert.equal(statusDuringLockdown.status, 200);
  assert.equal(statusDuringLockdown.headers['x-robots-tag'], 'noindex, follow');
  assert.match(statusDuringLockdown.body, /Palvelun tilaa ei voitu hakea\./);
  assert.equal((await get('/status', 'HEAD')).status, 200);
  assert.notEqual((await get('/auth/god')).status, 503, 'God login stays reachable during a lockdown');
  console.log('PASS: public lockdown returns 503 with Retry-After and keeps health and god login reachable');
  {
    const { availabilityReader, AVAILABILITY_GRACE_MS } = await import(pathToFileURL(`${root}/frontend/public-availability.mjs`));
    let clock = 1_000_000;
    let reply = 'error';
    const fetcher = async () => {
      if (reply === 'error') throw new Error('connection refused');
      if (reply === 'http-503') return new Response('{}', { status: 503 });
      return new Response(JSON.stringify({ available: reply === 'open' }), { status: 200 });
    };
    const read = availabilityReader('http://api.test/api', fetcher, () => clock, () => false, () => {});
    const step = async (next, ms = 2000) => { reply = next; clock += ms; return read(); };
    assert.equal(await step('error'), true, 'A fresh host without an answer stays open without the override');
    assert.equal(await step('open'), true);
    assert.equal(await step('error'), true, 'A failed read within the grace period keeps the last open answer');
    assert.equal(await step('http-503'), true, 'An HTTP error is a failed read, not a lockdown');
    assert.equal(await step('error', AVAILABILITY_GRACE_MS), false, 'A failure outlasting the grace period fails closed');
    assert.equal(await step('open'), true);
    assert.equal(await step('locked'), false, 'An explicit lockdown applies at once');
    assert.equal(await step('error'), false, 'A failed read after a lockdown does not reopen the site');
    reply = 'open';
    assert.equal(await read(), false, 'Answers are reused for one second');
  }
  {
    const { metricForUrl, createTiming, timedFetch, timingStore } = await import(pathToFileURL(`${root}/frontend/server-timing.mjs`));
    const api = 'http://127.0.0.1:8091/api';
    for (const [url, name] of [[`${api}/home?lang=fi`, 'api-home'], [`${api}/demonstrations?city=Turku`, 'api-list'],
      [`${api}/demonstrations/abc?lang=fi`, 'api-detail'], [`${api}/series/0123?lang=fi`, 'api-series'],
      [`${api}/calendar/2026/12`, 'api-calendar'], [`${api}/cities`, 'api-cities'], [`${api}/organizations/x`, 'api-organization'],
      [`${api}/public-status`, 'gate'], [`${api}/demonstrations/abc/related`, 'api-other'], ['https://elsewhere.test/api/home', 'fetch-other'],
      [new URL(`${api}/home`), 'api-home']]) {
      assert.equal(metricForUrl(url, api), name, String(url));
    }
    let clock = 0;
    const timing = createTiming(() => clock);
    timing.add('session', 3, 'private'); clock = 9;
    timing.add('api-list', 2); timing.add('api-list', 4);
    // Unknown names and invalid durations are dropped and do not move the last read.
    clock = 10; timing.add('secret-name', 1); timing.add('total', Number.NaN); timing.add('api-home', -1);
    clock = 12; timing.finishRender(1);
    assert.equal(timing.header(), 'session;dur=3.0;desc=private, api-list;dur=6.0;desc="2 reads", render;dur=3.0, app;dur=11.0, total;dur=12.0');
    const store = timingStore();
    const recorded = createTiming();
    const wrapped = timedFetch(async () => new Response('{}'), store, api);
    await store.run(recorded, () => wrapped(`${api}/cities`));
    await wrapped(`${api}/cities`);
    assert.match(recorded.header(), /^api-cities;dur=\d+\.\d, total;dur=/, 'Only reads inside the request are recorded, once');
    const failing = timedFetch(async () => { throw new Error('down'); }, store, api);
    await assert.rejects(store.run(recorded, () => failing(`${api}/home`)));
    assert.match(recorded.header(), /api-home;dur=/, 'A failed read is timed and still rejects');
  }
  console.log('PASS: Server-Timing uses fixed names and durations only, times session and API reads, and keeps failures');
  console.log('PASS: availability reads ride out failures for 15 minutes but apply a lockdown at once; a fresh host without an answer stays open');
  console.log('PASS: malformed URL, directory and traversal requests return 404 without crashing; real asset GET/HEAD and immutable caching');
  console.log('PASS: the HTTP server sends detail metadata, the robots header and the preview redirect');
} finally {
  child.kill('SIGTERM');
  hostApi.closeAllConnections?.();
  await new Promise(resolve => hostApi.close(resolve));
  await new Promise(resolve => hostSession.close(resolve));
}
