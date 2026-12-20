import type { PublicOrganization } from '../components/organization/types';
import { appConfig } from './config';
import { randomUUID } from 'node:crypto';
import { renderToStaticMarkup, renderToString } from 'react-dom/server';
import { App, preloadRouteScreen } from './App';
import type { AppLocale } from './config';
import InformationScreen from './InformationScreen';
import { SubmitFallback } from './SubmitFallback';
import { MaintenancePage } from './MaintenancePage';
import { submitProps } from './submit';
import type { SubmitBootstrap } from './submit';
import { detailMessages } from './detail';
import { detailPath } from './detail';
import { loadDetailHead, loadDetailPage, loadRelated, loadSeries, selectOccurrence, seriesNavigation, seriesPath } from './detail-route';
import type { DetailBootstrap, DetailSeries } from './detail-route';
import { catalog } from './i18n';
import { cacheGeneration, noRead, pendingReads, sentNoStore, settleRead, ttlCache, type ApiRead } from './server-cache';
import { listingProps, listingQuery, loadCityAdminStatus, loadListingPage } from './listing';
import type { ListingBootstrap } from './listing';
import { loadOrganization } from './organization';
import type { OrganizationBootstrap } from './organization';
import { dayLabel, findCity, helsinkiDay, loadCities, monthLabel, placePhrase } from './cities';
import type { CitiesData } from './cities';
import { CityDirectory } from '../components/cities/CityDirectory';
import { citiesMeta, todayMeta, cityItems, todayItems, discoveryStructuredData } from './discovery-meta';
import { calendarPlace, dateForDay, dayEventsQuery, loadCalendar, monthName, monthPath, selectedDay } from './calendar';
import CalendarScreen from './CalendarScreen';
import { CalendarFallback } from './CalendarFallback';
import type { CalendarBootstrap } from './calendar';
import type { HomeData } from '../pages/HomePage';
import { PrideDetails, pageCopyFor as prideTextFor, prideCopyFor, prideRoute } from './PrideScreen';
import ListingScreen from './ListingScreen';
import TodayScreen from './TodayScreen';
import CitiesPage from '../pages/CitiesPage';
import CampaignScreen from './CampaignScreen';
import FundraisingScreen from './FundraisingScreen';
import ContactScreen from './ContactScreen';
import CityAdminApplyScreen from './CityAdminApplyScreen';
import OrgRequestScreen from './OrgRequestScreen';
import OrgRequestStatusScreen from './OrgRequestStatusScreen';
import OrgRecoveryScreen from './OrgRecoveryScreen';
import OrganizationFillScreen from './OrganizationFillScreen';
import SuggestChangeScreen from './SuggestChangeScreen';
import ApiDocsScreen from './ApiDocsScreen';
import apiDocs from 'virtual:api-docs';
import StatusScreen from './StatusScreen';
import CancelLinkScreen from './CancelLinkScreen';
import VolunteerConfirmScreen from './VolunteerConfirmScreen';
import FollowScreen from './FollowScreen';
import { followCopy } from './follow';
import EmailConfirmScreen from './EmailConfirmScreen';
import OrgInviteScreen from './OrgInviteScreen';
import DeveloperScreen from './DeveloperScreen';
import ProfileScreen from './ProfileScreen';
import AccountSettingsScreen from './AccountSettingsScreen';
import NotificationsScreen from './NotificationsScreen';
import PasswordResetRequestScreen from './PasswordResetRequestScreen';
import RegisterScreen from './RegisterScreen';
import PasswordResetScreen from './PasswordResetScreen';
import CaseAnswerScreen from './CaseAnswerScreen';
import ForcedPasswordScreen from './ForcedPasswordScreen';
import ForcedIdentityScreen from './ForcedIdentityScreen';
import { forcedIdentityPath, forcedPasswordPath, forcedRedirect } from './forced-route';
import RegisterNextStepsScreen from './RegisterNextStepsScreen';
import LogoutScreen from './LogoutScreen';
import LoginScreen from './LoginScreen';
import { loginLegacyLocation } from './login-route';
import { accountCopyFor } from './account-settings-route';
import { notificationsCopy } from './notifications-route';
import { loadProfile, profileTitle } from './profile-route';
import type { ProfileInitial } from './profile-route';
import { volunteerConfirmCopyFor } from './volunteer-confirm';
import { emailConfirmCopy } from './email-confirm';
import { orgInviteCopy, orgInviteIdPattern } from './org-invite';
import { orgRequestCopy } from './org-request-route';
import { loadCancelLink, cancelLinkText, type CancelLinkState } from './cancel-link';
import { loadStatus, statusCopyEn, statusTitle, type ServiceStatus } from './status';
import { loadSuggestion, suggestionCopyEn, suggestionTitle, suggestionLead, type SuggestionDemo } from './suggest-change';
import { helsinkiToday, loadFundraisingData, fundraisingExtras, withoutAccount } from './fundraising';
import { fundraisingData as fundraisingBundled } from './FundraisingScreen';
export { fundraisingDetails, fundraisingExtras, activeMobilepayUrl } from './fundraising';
export { readReminderLink } from './fundraising-reminder';
// Re-exported for scripts/verify_public_host.mjs: the related list parses in the browser only.
export { parseRelated } from '../components/detail/useRelatedDemos';
import { BAR_STYLESHEET, barMilestone, dismissScript } from './fundraising-bar';
export { barPhase, barMilestone, isDismissed, normalizeBar, dismissScript, shortDate } from './fundraising-bar';
import { campaignPath, loadCampaignPublication } from './campaign-route';
import { routeForPath, routeMeta } from './routes';
import type { RouteMeta } from './routes';
import { fetchSession, sessionCookieHeader } from './session-server';
import { edgeCandidate } from './edge-cache';
import type { EdgeCandidate } from './edge-cache';
export { sessionCookieHeader } from './session-server';
export { edgeHeaders, edgeTtl } from './edge-cache';
export { clearServerCaches } from './server-cache';
import type { SessionSummary } from './session';

/**
 * Standalone public document rendering.
 *
 * The server writes the document head (title, description, robots, social
 * previews, favicons, theme bootstrap and stylesheets) and an empty app root.
 * Event pages render in the browser. Information pages render their React
 * content on the server and hydrate the shared controls in the browser.
 * Routes whose metadata comes from an event do one projected API read for the
 * head; the page body is still fetched by the browser.
 */

export type RenderInput = {
  path: string;
  origin: string;
  /** Public API base the browser uses; also the fallback read base. */
  apiBase: string;
  /** Preferred server-side read base, e.g. the API on loopback. */
  apiReadBase?: string;
  sessionUrl: string;
  flaskSocketPath?: string;
  clientIp?: string;
  cloudflareIp?: string;
  cookie?: string;
  doNotTrack?: boolean;
  /** Raw query string; used only to detect the Flask preview fallback. */
  search?: string;
  publicUnavailable?: boolean;
  headOnly?: boolean;
  /** Records a Server-Timing metric (fixed names, durations only). */
  timing?: (name: string, milliseconds: number, description?: string) => void;
};

export type RenderAssets = { head: string; scripts: string; home?: string; detail?: string; caseAnswer?: string; listing?: string; organization?: string; cities?: string; today?: string; submit?: string; calendar?: string; calendarYear?: string; godAuth?: string; campaign?: string; fundraising?: string; contact?: string; follow?: string; cityAdmin?: string; orgRequest?: string; orgRequestStatus?: string; orgRecovery?: string; organizationFill?: string; suggestChange?: string; cancelLink?: string; volunteerConfirm?: string; emailConfirm?: string; orgInvite?: string; developer?: string; profile?: string; accountSettings?: string; passwordResetRequest?: string; login?: string; notifications?: string; register?: string; logout?: string; registerNextSteps?: string; forcedPassword?: string; forcedIdentity?: string; passwordReset?: string; status?: string; pride?: string; information?: string };

export type RenderResult = {
  status: number;
  html: string;
  headers?: Record<string, string | string[]>;
  /** Absolute or site-relative redirect target; the server sends Location. */
  redirect?: string;
  /** Set only when the page is the same for every anonymous visitor (edge-cache.ts). */
  edge?: EdgeCandidate;
};

const escapeHtml = (value: string) => value
  .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
  .replaceAll('"', '&quot;').replaceAll("'", '&#39;');

/** JSON in a script element must not be able to close the element. */
const serialize = (value: unknown) => JSON.stringify(value)
  .replaceAll('<', '\\u003c').replaceAll('>', '\\u003e')
  .replaceAll('&', '\\u0026').replaceAll('\u2028', '\\u2028').replaceAll('\u2029', '\\u2029');

/** The existing detail stylesheet; the host page uses the same markup. */
const DETAIL_STYLESHEET = '/static/css/public-detail.css?v=20261211-cls-2';

/**
 * The home batch is the same for every anonymous visitor, so the server reads it
 * once and inlines it. The browser then paints cards without a second request.
 */
const HOME_CACHE_TTL_MS = 30_000;
const HOME_TIMEOUT_MS = 1200;
/** Opts the home page and the listings into the cross-document transition
 * between them. Pages without it navigate normally. */
const PAGE_TRANSITION_STYLESHEET = '<link rel="stylesheet" href="/static/css/page-transition.css?v=20261112-1">';
const homeBatches = ttlCache<HomeData>(HOME_CACHE_TTL_MS, 4);

function validHomeData(value: unknown): value is HomeData {
  if (!value || typeof value !== 'object') return false;
  const data = value as Record<string, unknown>;
  if (!Array.isArray(data.events) || data.events.length > 50 || typeof data.recommended !== 'boolean') return false;
  return data.events.every((event) => {
    if (!event || typeof event !== 'object') return false;
    const item = event as Record<string, unknown>;
    return typeof item._id === 'string' && typeof item.title === 'string';
  });
}

/** The home batch; `outdated` when the API answered with `no-store` (see ApiRead). */
function loadHomeBatch(readBase: string, locale: string): Promise<ApiRead<HomeData>> {
  const key = `${readBase}\n${locale}`;
  const cached = homeBatches.get(key);
  if (cached) return Promise.resolve({ data: cached, outdated: false });
  // Visitors arriving while the batch is being read share that one read, as the listings do.
  const running = homeBatchPending.get(key);
  if (running) return running;
  const promise: Promise<ApiRead<HomeData>> = readHomeBatch(readBase, locale, key, cacheGeneration())
    .finally(() => { settleRead(homeBatchPending, key, promise); });
  homeBatchPending.set(key, promise);
  return promise;
}

const homeBatchPending = pendingReads<Promise<ApiRead<HomeData>>>();

async function readHomeBatch(readBase: string, locale: string, key: string, since: number): Promise<ApiRead<HomeData>> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), HOME_TIMEOUT_MS);
  try {
    const response = await fetch(`${readBase}/home?lang=${encodeURIComponent(locale)}`, {
      signal: controller.signal, credentials: 'omit', headers: { Accept: 'application/json' },
    });
    if (!response.ok) return noRead();
    const data = await response.json();
    if (!validHomeData(data)) return noRead();
    const outdated = sentNoStore(response);
    if (!outdated) homeBatches.set(key, data, since);
    return { data, outdated };
  } catch {
    // The page still works: the browser retries its own request after hydration.
    return noRead();
  } finally {
    clearTimeout(timer);
  }
}

// VELOCITY: let the browser fetch a public page when the visitor shows intent to open it
// (hover or press on desktop, viewport heuristics on phones), so the click opens it without a
// server round trip. Prefetch only, never prerender: no script runs for pages the visitor never
// opens. Only the anonymous public pages in deploy/cloudflare/public-html-cache-rule.json are
// listed; everything else (sign-in, admin, language switch, cancel links, APIs) is never fetched
// ahead. Server-side analytics and logout already ignore requests marked Sec-Purpose: prefetch.
export const PREFETCH_PATHS = [
  '/', '/demonstrations', '/cities', '/mielenosoitukset-tanaan', '/mielenosoitukset-tanaan/*',
  '/city/*', '/tag/*', '/demonstration/*', '/organization/*', '/calendar/*',
  '/info', '/ohjeet', '/privacy', '/terms',
] as const;

export const SPECULATION_RULES = JSON.stringify({
  prefetch: [{
    where: { and: [
      { href_matches: PREFETCH_PATHS.map(pathname => ({ pathname })) },
      // Cloudflare refuses a prefetch it cannot serve from its cache, so only links the host
      // marks cacheable are fetched ahead: no query, except a series page choosing its occurrence.
      { or: [
        { not: { href_matches: { pathname: '*', search: '(.+)' } } },
        { href_matches: { pathname: '/demonstration/*/children', search: 'occurrence=([^&]+)' } },
      ] },
      { not: { selector_matches: '[rel~="nofollow"], [data-no-prefetch], [download], [target="_blank"]' } },
    ] },
    eagerness: 'moderate',
  }],
});

function headMarkup(options: {
  title: string; description: string; robots: string; canonical: string | null;
  url: string; origin: string; locale: string; assets: string;
  siteAnalyticsEnabled: boolean;
  image?: string | null;
  jsonLd?: unknown;
  extraHead?: string;
}) {
  const ogImage = options.image ?? `${options.origin}/static/images/og-default.jpg`;
  return `<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<link rel="preconnect" href="https://cdn2.mielenosoitukset.fi">
<script>
  (function () {
    let theme = null;
    try { theme = localStorage.getItem('theme'); } catch (e) {}
    if (!theme) {
      try {
        const user = JSON.parse(localStorage.getItem('current_user') || 'null');
        if (user && typeof user.dark_mode === 'boolean') theme = user.dark_mode ? 'dark' : 'light';
      } catch (e) {}
    }
    if (!theme) theme = window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    const root = document.documentElement;
    root.classList.add('js');
    root.classList.toggle('dark', theme === 'dark');
    root.classList.toggle('light', theme !== 'dark');
  })();
</script>
<link rel="alternate" type="application/rss+xml" title="Mielenosoitukset.fi: RSS" href="${escapeHtml(options.origin)}/demonstrations.rss">
<title>${escapeHtml(options.title)}</title>
<meta name="description" content="${escapeHtml(options.description)}" />
<meta name="keywords" content="mielenosoitukset, aktivismi, Suomi" />
<meta name="robots" content="${escapeHtml(options.robots)}" />
${options.canonical ? `<link rel="canonical" href="${escapeHtml(options.canonical)}">` : ''}
<meta name="author" content="Mielenosoitukset.fi" />
<meta name="theme-color" content="#007bff" />
<link rel="apple-touch-icon" sizes="180x180" href="/static/icons/icon_apple-touch-icon.png">
<link rel="icon" type="image/png" sizes="32x32" href="/static/icons/icon_favicon-32x32.png">
<link rel="icon" type="image/png" sizes="16x16" href="/static/icons/icon_favicon-16x16.png">
<link rel="manifest" href="/manifest.json">
<link rel="shortcut icon" href="/static/icons/favicon.ico" type="image/x-icon">
<meta property="og:title" content="${escapeHtml(options.title)}" />
<meta property="og:description" content="${escapeHtml(options.description)}" />
<meta property="og:image" content="${escapeHtml(ogImage)}" />
<meta property="og:url" content="${escapeHtml(options.url)}" />
<meta property="og:type" content="website" />
<meta property="og:site_name" content="Mielenosoitukset.fi" />
<meta property="og:locale" content="${escapeHtml(options.locale)}_FI" />
<meta name="twitter:card" content="summary_large_image" />
<meta name="twitter:title" content="${escapeHtml(options.title)}" />
<meta name="twitter:description" content="${escapeHtml(options.description)}" />
<meta name="twitter:image" content="${escapeHtml(ogImage)}" />
<meta name="twitter:site" content="@Mielenosoitukset" />
<meta name="twitter:creator" content="@Mielenosoitukset" />
<meta name="twitter:image:alt" content="${options.locale === 'en' ? 'Demonstration image' : 'Mielenosoituksen kuva'}" />
${options.jsonLd ? `<script type="application/ld+json">${serialize(options.jsonLd)}</script>` : ''}
<link rel="stylesheet" href="/static/css/public-base.css?v=d72b2e6af8">
<link rel="stylesheet" href="/static/css/public-fonts.css?v=665ee46844">
<link rel="stylesheet" href="/static/fa-subset/fa-subset.css?v=a757eecc32">
<link rel="stylesheet" href="/static/css/public-shell.css?v=1526cb87d5">
${options.extraHead ?? ''}
<script type="speculationrules">${SPECULATION_RULES}</script>
${options.siteAnalyticsEnabled ? `<script src="https://cdn2.mielenosoitukset.fi/vendor/web-vitals/6.2.2/web-vitals.iife.js" integrity="sha256-Hl6bmva41xz+9QjlqGnFO0zyu8ytjJtaxmTDTpP2FRo=" defer crossorigin="anonymous"></script>
<script src="/static/js/site_analytics.js" defer></script>` : ''}
${options.assets}`;
}

function notFoundDocument(locale: AppLocale = 'fi') {
  return `<!DOCTYPE html><html lang="${locale === 'en' ? 'en' : 'fi'}"><head>
<meta charset="UTF-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta name="robots" content="noindex, follow" /><title>404 | Mielenosoitukset.fi</title>
<link rel="stylesheet" href="/static/css/public-fonts.css?v=665ee46844"><link rel="stylesheet" href="/static/css/public-error.css?v=ca0643fded"></head>
<body><main id="main-content" class="container-main-content"><h1>404</h1>
${locale === 'en' ? '<p>The page you were looking for was not found.</p>' : ''}<p><a href="/">${locale === 'en' ? 'Back to the front page' : 'Mielenosoitukset.fi'}</a></p></main></body></html>`;
}

function unavailableDocument(locale: AppLocale = 'fi') {
  const en = locale === 'en';
  return `<!DOCTYPE html><html lang="${en ? 'en' : 'fi'}">`+'<head><meta charset="UTF-8" />'
    + '<meta name="viewport" content="width=device-width, initial-scale=1" />'
    + '<meta name="robots" content="noindex, follow" />'
    + `<title>${en ? 'The service is not available right now' : 'Palvelu ei ole juuri nyt käytettävissä'}</title>`
    + '<style>body{margin:0;font:1rem/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f5f7fb;color:#1a2233}main{max-width:36rem;margin:12vh auto 0;padding:0 1.25rem}h1{font-size:1.6rem;line-height:1.25;margin:0 0 1rem}p{margin:0 0 1rem}a{color:#0a3a9f;font-weight:600}a:focus-visible{outline:3px solid #0a3a9f;outline-offset:3px}@media (prefers-color-scheme:dark){body{background:#12151c;color:#e8ecf4}a{color:#9db8ff}a:focus-visible{outline-color:#9db8ff}}</style></head>'
    + `<body><main id="main-content"><h1>${en ? 'The service is not available right now' : 'Palvelu ei ole juuri nyt käytettävissä'}</h1>`
    + `<p>${en ? 'Please try again in a moment.' : 'Yritä hetken kuluttua uudelleen.'}</p>`
    + `<p><a href="/status">${en ? 'See the service status' : 'Katso palvelun tila'}</a></p></main></body></html>`;
}

/** Resolves to null when the read takes longer than the page should wait for an optional part. */
function within<T>(read: Promise<T | null>, milliseconds: number): Promise<T | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<null>(resolve => { timer = setTimeout(() => resolve(null), milliseconds); });
  return Promise.race([read, late]).finally(() => clearTimeout(timer));
}

/** Starts the optional linked-events read alongside the event read when the event id is already known. */
function earlyRelated(identifier: string, config: ReturnType<typeof appConfig>, readBase: string) {
  if (!/^[a-f\d]{24}$/i.test(identifier)) return null;
  const id = identifier.toLowerCase();
  return { id, rows: loadRelated(id, config, readBase) };
}

/** Adds what the server needs to render the detail body; without a usable event the browser renders it. */
async function withServerEvent(loaded: Extract<Awaited<ReturnType<typeof loadDetailPage>>, { status: 'ready' }>,
  config: ReturnType<typeof appConfig>, readBase: string, input: RenderInput,
  early: ReturnType<typeof earlyRelated> = null): Promise<DetailBootstrap> {
  if (!loaded.event) return loaded.bootstrap;
  // An identifier can be an alias of another event: use the early read only when it is this event's.
  const related = await (early?.id === loaded.event._id ? early.rows : loadRelated(loaded.event._id, config, readBase));
  // The page shows description_html when it has it, so the raw description would only
  // double the inline bootstrap. The server render and the bootstrap use this same object.
  const event = typeof loaded.event.description_html === 'string' ? { ...loaded.event, description: '' } : loaded.event;
  return { ...loaded.bootstrap, event, ...(related ? { related } : {}), renderedAt: Date.now(),
    href: `${config.origin}${input.path}${input.search ?? ''}` };
}

export async function renderPage(input: RenderInput, assets: RenderAssets): Promise<RenderResult> {
  const route = routeForPath(input.path);
  if (!route) return { status: 404, html: notFoundDocument() };
  if (input.publicUnavailable && route.name !== 'god-auth' && route.name !== 'status') {
    return { status: 503, headers: { 'Retry-After': '60', 'X-Robots-Tag': 'noindex' },
      html: '<!DOCTYPE html><html lang="fi"><head>' + headMarkup({
        title: 'Palvelu on tilapäisesti suljettu | Mielenosoitukset.fi', description: '', robots: 'noindex',
        canonical: null, url: input.origin + input.path, origin: input.origin, locale: 'fi',
        assets: assets.head, siteAnalyticsEnabled: false,
      }) + '</head><body>' + renderToStaticMarkup(<MaintenancePage />) + '</body></html>' };
  }
  const calendarRoute = route.name === 'calendar' || route.name === 'calendar-year';
  if (calendarRoute) {
    const query = new URLSearchParams(input.search ?? '');
    if (query.has('city')) {
      const value = query.get('city')!;
      const city = value ? findCity(value) : undefined;
      if (value && !city) return { status:404, html:notFoundDocument() };
      query.delete('city');
      return { status:302, html:'', redirect: monthPath({ ...route, city: city?.key }) + (query.size ? `?${query}` : '') };
    }
    const normalized = route.city ? input.path.replace(/^\/city\/[^/]+/, `/city/${route.city}`) : input.path;
    if (!normalized.endsWith('/') || normalized !== input.path) {
      return { status:308, html:'', redirect: `${normalized.endsWith('/') ? normalized : `${normalized}/`}${input.search ?? ''}` };
    }
  }
  const readBase = input.apiReadBase ?? input.apiBase;
  // A page built from an API answer that may predate the latest change (sent
  // with no-store) gets no-store as well, so the edge never keeps it. Local to
  // this render: renders interleave.
  let outdatedRead = false;
  const used = <T,>(read: ApiRead<T> | null): T | null => {
    if (read?.outdated) outdatedRead = true;
    return read?.data ?? null;
  };
  if (route.name === 'today' && route.value && !findCity(route.value)) {
    return { status: 404, html: notFoundDocument(), headers: { 'X-Robots-Tag': 'noindex, follow' } };
  }
  const organizationRead = route.name === 'organization' || route.name === 'organization-fill' ? loadOrganization(readBase, route.id) : null;
  const citiesRead = route.name === 'cities' ? loadCities(readBase) : null;
  const calendarRead = calendarRoute ? loadCalendar(readBase, route) : null;
  let sessionUrl = input.sessionUrl;
  const translationJoin = route.name === 'information' && route.page === 'translations' && !input.headOnly;
  // Each GET mints a one-time form token in the visitor's session, so it is never shared.
  const contactForm = route.name === 'contact' && !input.headOnly;
  let responseCookies: string[] = [];
  // Only Flask's session cookie can change the session answer; other cookies read the shared summary.
  const sessionCookie = sessionCookieHeader(input.cookie);
  if (route.name === 'organization' && sessionCookie) {
    const scoped = new URL(sessionUrl);
    scoped.searchParams.set('organization_id', route.id);
    sessionUrl = scoped.href;
  }
  if (translationJoin && sessionCookie) {
    const scoped = new URL(sessionUrl);
    scoped.searchParams.set('translation_join', '1');
    sessionUrl = scoped.href;
  }
  if (contactForm) {
    const scoped = new URL(sessionUrl);
    scoped.searchParams.set('contact_form', '1');
    sessionUrl = scoped.href;
  }
  const sessionStarted = performance.now();
  const summary: SessionSummary = await fetchSession(sessionUrl, sessionCookie,
    1200, input.flaskSocketPath, input.origin, input.clientIp, input.cloudflareIp,
    translationJoin || contactForm ? cookies => { responseCookies = cookies; } : undefined, contactForm);
  input.timing?.('session', performance.now() - sessionStarted, sessionCookie || contactForm ? 'private' : 'shared');
  const session = input.doNotTrack || route.name === 'god-auth'
    ? { ...summary, siteAnalyticsEnabled: false, matomoEnabled: false }
    : summary;
  const config = appConfig({
    origin: input.origin, apiBase: input.apiBase, locale: session.locale,
    path: input.path, locales: session.locales,
  });
  const text = catalog(config.locale);
  // The plain view of the current month opens on today: read today's events alongside the month summary.
  const calendarToday = route.name === 'calendar' && !input.search && helsinkiDay().slice(0, 7) === dateForDay(route, 1).slice(0, 7)
    ? helsinkiDay() : null;
  const calendarTodayRead = calendarToday && route.name === 'calendar'
    ? loadListingPage(readBase, dayEventsQuery(route, calendarToday, 1, config.locale)) : null;
  // Like Flask's before_app_request: an account with a required step sees only that step and sign-out.
  if (session.authenticated && (session.forced?.password || session.forced?.identity)
    && route.name !== 'forced-password' && route.name !== 'forced-identity' && (route.name as string) !== 'logout') {
    return { status: 302, html: '', redirect: session.forced.password ? forcedPasswordPath : forcedIdentityPath,
      headers: { 'Cache-Control': 'private, no-store' } };
  }

  let meta: RouteMeta = routeMeta(route, config, text);
  let detail: DetailBootstrap | undefined;
  let series: DetailSeries | undefined;
  let home: HomeData | null = null;
  let listing: ListingBootstrap | undefined;
  let organization: OrganizationBootstrap | undefined;
  let cities: CitiesData | null | undefined;
  let submission: SubmitBootstrap | undefined;
  let calendar: CalendarBootstrap | undefined;
  let status = 200;
  let jsonLd: unknown;
  let extraHead = '';
  let noscript = config.locale === 'en'
    ? '<noscript><p class="container-main-content">Mielenosoitukset.fi uses JavaScript. '
      + '<a href="/demonstrations">All demonstrations</a> · <a href="/calendar/">Calendar</a></p></noscript>'
    : '<noscript><p class="container-main-content">Mielenosoitukset.fi käyttää JavaScriptiä. '
      + '<a href="/demonstrations">Kaikki mielenosoitukset</a> · <a href="/calendar/">Kalenteri</a></p></noscript>';
  const headers: Record<string, string | string[]> = {};
  if (responseCookies.length) headers['Set-Cookie'] = responseCookies;
  let appMarkup = '';
  let today: string | undefined;
  let fundraisingData: Record<string, unknown> | null | undefined;
  let campaignVisible: boolean | undefined;
  if (route.name === 'api-docs') {
    extraHead = '<link rel="stylesheet" href="/static/css/public-api-docs.css?v=20261120-plain-headers-1">';
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<div id="api-docs-page" dangerouslySetInnerHTML={{ __html: renderToStaticMarkup(<ApiDocsScreen {...apiDocs} locale={config.locale} />) }} />} />);
  }
  if (route.name === 'information') {
    if (route.page === 'info') {
      // Anonymous visitors would land on a login page while the campaign is private.
      campaignVisible = session.authenticated || await loadCampaignPublication(readBase);
    }
    extraHead = (assets.information ?? '') + (route.page === 'info' ? `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">` : '');
    if (route.page === 'guides') {
      extraHead += '<link rel="stylesheet" href="/static/css/public-guides.css?v=564d8f05ca">';
    }
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<InformationScreen page={route.page} session={session} campaign={campaignVisible} />} />);
  }

  if (route.name === 'fundraising') {
    // Public from the start; it has its own pre-launch state. Until the first
    // collection day (Helsinki time) it is not indexed. Not part of the campaign gate.
    today = helsinkiToday();
    fundraisingData = await loadFundraisingData(readBase);
    headers['Cache-Control'] = 'private, no-store';
    if (fundraisingExtras(fundraisingData ?? fundraisingBundled, today).pre_launch) {
      headers['X-Robots-Tag'] = 'noindex, follow';
      meta = { ...meta, robots: 'noindex, follow' };
    }
    // Confirmation and removal links from the reminder mails carry a one-time token: never indexed.
    if (new URLSearchParams(input.search ?? '').has('muistutus')) {
      headers['X-Robots-Tag'] = 'noindex, nofollow';
      meta = { ...meta, robots: 'noindex, nofollow' };
    }
    extraHead = (assets.fundraising ?? '')
      + '<link rel="stylesheet" href="/static/css/public-content.css?v=20261120-fundraising-ux-4">'
      + '<link rel="stylesheet" href="/static/css/campaign.css?v=0d36193493">';
    // The whole page is in the server-rendered document; no fallback is needed.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<FundraisingScreen config={config} today={today} data={fundraisingData} />} />);
  }

  if (route.name === 'campaign') {
    // The Flask gate: signed-in preview until the campaign is published.
    const published = await loadCampaignPublication(readBase);
    const gatedPath = campaignPath;
    if (!published && !session.authenticated) {
      return { status: 302, html: '', redirect: `${config.urls.login}?next=${encodeURIComponent(gatedPath)}`,
        headers: { 'Cache-Control': 'private, no-store', 'X-Robots-Tag': 'noindex, nofollow' } };
    }
    // The phase depends on the Helsinki date, so the page is never cached across a phase boundary.
    today = helsinkiToday();
    fundraisingData = (await loadFundraisingData(readBase)) ?? { ...(fundraisingBundled as Record<string, unknown>) };
    headers['Cache-Control'] = 'private, no-store';
    // Confirmation and removal links carry a one-time token: never indexed.
    const privateLink = new URLSearchParams(input.search ?? '').has('avajaiset');
    if (privateLink) {
      headers['X-Robots-Tag'] = 'noindex, nofollow';
      meta = { ...meta, robots: 'noindex, nofollow' };
    }
    if (!published) {
      headers['X-Robots-Tag'] = 'noindex, nofollow';
      meta = { ...meta, robots: 'noindex, nofollow' };
    }
    {
      extraHead = (assets.campaign ?? '')
        + '<link rel="stylesheet" href="/static/css/campaign.css?v=0d36193493">'
        + '<link rel="stylesheet" href="/static/css/campaign-v2.css?v=35ad1794a5">'
        + '<link rel="stylesheet" href="/static/css/campaign-opening.css?v=20261116-opening-1">';
      noscript = config.locale === 'en'
        ? '<noscript><p class="container-main-content">This page works best with JavaScript enabled. Signing up needs it.</p></noscript>'
        : '<noscript><p class="container-main-content">Sivu toimii parhaiten, kun JavaScript on käytössä. '
          + 'Ilmoittautuminen tarvitsee sen.</p></noscript>';
      appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
        serverPage={<CampaignScreen config={config} today={today} data={fundraisingData} />} />);
    }
  }

  let organizationFill: PublicOrganization | undefined;
  let suggestionDemo: SuggestionDemo | undefined;
  let serviceStatus: ServiceStatus | null = null;
  if (route.name === 'status') {
    headers['X-Robots-Tag'] = 'noindex, follow';
    serviceStatus = await loadStatus(readBase);
    meta = { title: `${config.locale === 'en' ? statusCopyEn.title : statusTitle} — Mielenosoitukset.fi`, description: config.locale === 'en' ? statusCopyEn.description : 'Mielenosoitukset.fi-palvelun tila ja saatavuus.',
      canonical: `${config.origin}/status`, robots: 'noindex, follow' };
    extraHead = (assets.status ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<StatusScreen status={serviceStatus} locale={config.locale} />} />);
  }
  let cancelLink: CancelLinkState | undefined;
  if (route.name === 'cancel-link') {
    // The link is a bearer secret: never cached, never indexed, no referrer to other sites.
    const loaded = await loadCancelLink(readBase, route.token);
    if (loaded.state === 'unavailable') {
      return { status: 503, html: unavailableDocument(config.locale), headers: { 'Cache-Control': 'no-store', 'Retry-After': '30', 'X-Robots-Tag': 'noindex' } };
    }
    cancelLink = loaded;
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    meta = { title: `${cancelLinkText(config.locale).title} | Mielenosoitukset.fi`, description: cancelLinkText(config.locale).title,
      canonical: null, robots: 'noindex, nofollow' };
    extraHead = (assets.cancelLink ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<CancelLinkScreen link={cancelLink} token={route.token} done={new URLSearchParams(input.search ?? '').get('done') ?? ''} />} />);
  }
  if (route.name === 'suggest-change') {
    const loaded = await loadSuggestion(readBase, route.id);
    if (loaded.status === 'not-found') return { status: 302, html: '', redirect: config.urls.home };
    if (loaded.status === 'unavailable') {
      return { status: 503, html: unavailableDocument(config.locale), headers: { 'Cache-Control': 'no-store', 'Retry-After': '30' } };
    }
    suggestionDemo = loaded.demo;
    meta = { title: `${config.locale === 'en' ? suggestionCopyEn.title : suggestionTitle} | Mielenosoitukset.fi`, description: config.locale === 'en' ? suggestionCopyEn.lead : suggestionLead,
      canonical: null, robots: 'noindex, follow' };
    extraHead = (assets.suggestChange ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<SuggestChangeScreen demo={suggestionDemo} locale={config.locale} />} />);
  }
  if (route.name === 'organization-fill') {
    const loaded = await organizationRead!;
    if (loaded.status === 'not-found') return { status: 302, html: '', redirect: config.urls.home };
    if (loaded.status === 'unavailable') {
      return { status: 503, html: unavailableDocument(config.locale), headers: { 'Cache-Control': 'no-store', 'Retry-After': '30' } };
    }
    organizationFill = loaded.profile;
    meta = config.locale === 'en'
      ? { title: `Complete the organization's details - ${organizationFill.name} | Mielenosoitukset.fi`,
        description: "Help complete this organization's profile.", canonical: null, robots: 'noindex, follow' }
      : { title: `Täydennä järjestön tietoja - ${organizationFill.name} | Mielenosoitukset.fi`,
        description: 'Auta täydentämään tämän organisaation profiilia.', canonical: null, robots: 'noindex, follow' };
    // The form uses the shared .detail-button contract.
    extraHead = (assets.organizationFill ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // A plain form that posts to Flask; only adding social media rows needs JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<OrganizationFillScreen profile={organizationFill} locale={config.locale} />} />);
  }

  if (route.name === 'city-admin') {
    headers['Cache-Control'] = 'private, no-store';
    extraHead = (assets.cityAdmin ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The page renders its own no-JavaScript fallback inside the form card.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<CityAdminApplyScreen session={session} apiBase={config.apiBase} locale={config.locale} />} />);
  }

  if (route.name === 'org-request') {
    headers['Cache-Control'] = 'private, no-store';
    // The ?kutsu= invitation token is in this page's address; it must not travel in a Referer.
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.orgRequest ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The page renders its own no-JavaScript fallback inside the form card.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<OrgRequestScreen session={session} />} />);
  }

  if (route.name === 'org-recovery') {
    headers['Cache-Control'] = 'private, no-store';
    extraHead = (assets.orgRecovery ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<OrgRecoveryScreen session={session} />} />);
  }

  if (route.name === 'org-request-status') {
    // The token is in the fragment and read in the browser; the server renders only the shell.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.orgRequestStatus ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = `<noscript><p class="container-main-content">${orgRequestCopy.noscript}</p></noscript>`;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<OrgRequestStatusScreen />} />);
  }

  if (route.name === 'developer') {
    // Per-account page: never cached or indexed. The data loads in the browser from the Go read routes.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    extraHead = (assets.developer ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<DeveloperScreen config={config} session={session} appId={route.appId} />} />);
  }

  if (route.name === 'volunteer-confirm') {
    // The link is a bearer secret and the page reads nothing: it only shows the button.
    // Never cached, never indexed, no referrer to other sites.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.volunteerConfirm ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = `<noscript><p class="container-main-content">${volunteerConfirmCopyFor(config.locale).noscript}</p></noscript>`;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<VolunteerConfirmScreen token={route.token} locale={config.locale} />} />);
  }

  if (route.name === 'email-confirm') {
    // The link is a bearer secret (a signed token naming the address) and the page reads
    // nothing: it only shows the button. Never cached, never indexed, no referrer.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.emailConfirm ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = `<noscript><p class="container-main-content">${emailConfirmCopy.noscript}</p></noscript>`;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<EmailConfirmScreen token={route.token} loginUrl={config.urls.login} locale={config.locale} />} />);
  }

  let orgInvite: { organizationId: string | null } | undefined;
  if (route.name === 'org-invite') {
    // Per-account page: never cached or indexed. The invitation is read in the browser from Go,
    // with the visitor's own session, so the server renders only the shell and the id from the link.
    const raw = new URLSearchParams(input.search ?? '').get('organization_id');
    orgInvite = { organizationId: raw && orgInviteIdPattern.test(raw) ? raw : raw ? 'invalid' : null };
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.orgInvite ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = `<noscript><p class="container-main-content">${orgInviteCopy.noscript}</p></noscript>`;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<OrgInviteScreen organizationId={orgInvite.organizationId} loginUrl={config.urls.login} logoutUrl={config.urls.logout} />} />);
  }

  if (route.name === 'account-settings') {
    // Per-account page: never cached or indexed. The data loads in the browser from the Go read route.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    extraHead = (assets.accountSettings ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = `<noscript><p class="container-main-content">${accountCopyFor(config.locale).noscript}</p></noscript>`;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<AccountSettingsScreen config={config} session={session} />} />);
  }

  if (route.name === 'notifications') {
    // Per-account page: never cached or indexed. The list loads in the browser from the Flask JSON endpoint.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    extraHead = (assets.notifications ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = `<noscript><p class="container-main-content">${notificationsCopy.noscript}</p></noscript>`;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<NotificationsScreen config={config} session={session} />} />);
  }

  if (route.name === 'login') {
    // A signed-in visitor goes to Flask's own GET, which redirects to the normalised next.
    if (session.authenticated) return { status: 302, html: '', redirect: loginLegacyLocation(input.search ?? ''),
      headers: { 'Cache-Control': 'private, no-store' } };
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.login ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The forms are plain HTML that post to Flask, so they work without JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<LoginScreen config={config} search={input.search ?? ''} />} />);
  }

  if (route.name === 'case-answer') {
    // The path carries a private link token: never cache, never send it on as a referrer.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.caseAnswer ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // Every call goes through Flask's JSON API with the token in the body, so the page needs JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<CaseAnswerScreen config={config} token={route.token} />} />);
  }

  if (route.name === 'password-reset') {
    // The path carries the reset token: never cache, never send it on as a referrer.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.passwordReset ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The form is plain HTML that posts to Flask, so it works without JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<PasswordResetScreen config={config} token={route.token} />} />);
  }

  if (route.name === 'forced-password' || route.name === 'forced-identity') {
    const page = route.name === 'forced-password' ? 'password' : 'identity';
    // Like Flask's login_required, then its order of steps; Flask checks everything again on POST.
    if (!session.authenticated && !session.unverified) return { status: 302, html: '',
      redirect: `${config.urls.login}?next=${encodeURIComponent(input.path)}`, headers: { 'Cache-Control': 'private, no-store' } };
    const elsewhere = session.authenticated ? forcedRedirect(page, session.forced, config.urls.settings) : null;
    if (elsewhere) return { status: 302, html: '', redirect: elsewhere, headers: { 'Cache-Control': 'private, no-store' } };
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    extraHead = (page === 'password' ? assets.forcedPassword ?? '' : assets.forcedIdentity ?? '')
      + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The forms are plain HTML that post to Flask, so they work without JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={page === 'password' ? <ForcedPasswordScreen config={config} session={session} />
        : <ForcedIdentityScreen config={config} session={session} />} />);
  }

  if (route.name === 'register-next-steps') {
    // The address comes from Flask's session after hydration; the shell shows the session too.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    extraHead = (assets.registerNextSteps ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The resend form is plain HTML that posts to Flask, so it works without JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<RegisterNextStepsScreen config={config} />} />);
  }

  if (route.name === 'logout') {
    // Like Flask: a signed-out visitor goes to the login page. The form carries this account's token.
    if (!session.authenticated && !session.unverified) return { status: 302, html: '', redirect: config.urls.login,
      headers: { 'Cache-Control': 'private, no-store' } };
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    extraHead = (assets.logout ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The form is plain HTML that posts to Flask, so it works without JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<LogoutScreen config={config} session={session} />} />);
  }

  if (route.name === 'register') {
    // Same for every visitor, but the shared header shows the session: never cache.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.register ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The form is plain HTML that posts to Flask, so it works without JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<RegisterScreen config={config} />} />);
  }

  if (route.name === 'password-reset-request') {
    // Same for every visitor, but the shared header shows the session: never cache.
    headers['Cache-Control'] = 'private, no-store';
    headers['X-Robots-Tag'] = 'noindex, nofollow';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.passwordResetRequest ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The form is plain HTML that posts to Flask, so it works without JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<PasswordResetRequestScreen config={config} />} />);
  }

  let profile: ProfileInitial | undefined;
  if (route.name === 'profile') {
    // The public part, read without the visitor's cookie. The browser reads again with its own cookie
    // to learn whether this is the owner or another signed-in visitor.
    const loaded = await loadProfile(readBase, route.username);
    if (loaded.status === 'unavailable') {
      return { status: 503, html: unavailableDocument(config.locale), headers: { 'Cache-Control': 'no-store', 'Retry-After': '30', 'X-Robots-Tag': 'noindex' } };
    }
    profile = loaded;
    headers['X-Robots-Tag'] = 'noindex, follow';
    meta = loaded.status === 'ready'
      ? { ...meta, title: `${profileTitle(loaded.profile.displayname, config.locale)} | Mielenosoitukset.fi` }
      : { ...meta, title: `${config.locale === 'en' ? 'User profile not found' : 'Käyttäjäprofiilia ei löytynyt'} | Mielenosoitukset.fi` };
    if (loaded.status === 'not-found') status = 404;
    extraHead = (assets.profile ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The page itself is server-rendered; this only covers a failed script load.
    noscript = `<noscript><p class="container-main-content">${config.locale === 'en' ? 'This page works best with JavaScript enabled.' : 'Sivu toimii parhaiten, kun JavaScript on käytössä.'}</p></noscript>`;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<ProfileScreen config={config} session={session} username={route.username} initial={profile} />} />);
  }

  if (route.name === 'contact') {
    headers['Cache-Control'] = 'private, no-store';
    // The form uses the shared .detail-button contract.
    extraHead = (assets.contact ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    // The form is plain HTML that posts to Flask, so it works without JavaScript.
    noscript = '';
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<ContactScreen session={session} />} />);
  }

  if (route.name === 'follow') {
    // Links in the mails carry a one-time token in the fragment; the host never sees it. No referrer leaves the page.
    headers['Cache-Control'] = 'private, no-store';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = (assets.follow ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = `<noscript><p class="container-main-content">${followCopy.noscript}</p></noscript>`;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<FollowScreen locale={config.locale} />} />);
  }

  if (route.name === 'god-auth') {
    meta = { title: `${config.locale === 'en' ? 'Secure sign-in' : 'Turvallinen kirjautuminen'} | Mielenosoitukset.fi`, description: '', canonical: null, robots: 'noindex, nofollow' };
    headers['Cache-Control'] = 'no-store';
    headers['Referrer-Policy'] = 'no-referrer';
    extraHead = assets.godAuth ?? '';
    noscript = config.locale === 'en'
      ? '<noscript><p>Signing in to the god account needs JavaScript and passkey support.</p><a href="/users/auth/login">Regular sign-in</a></noscript>'
      : '<noscript><p>God-tilin kirjautuminen vaatii JavaScriptin ja passkey-tuen.</p><a href="/users/auth/login">Tavallinen kirjautuminen</a></noscript>';
  }

  if (route.name === 'submit') {
    const settings = session.submission;
    submission = { token: randomUUID().replaceAll('-', ''), locales: settings?.locales ?? ['fi'],
      defaultLanguage: settings?.defaultLanguage ?? 'fi', canEditDemo: settings?.canEditDemo ?? false,
      sent: new URLSearchParams(input.search ?? '').get('sent') === '1',
      conflict: new URLSearchParams(input.search ?? '').get('conflict') === '1' };
    meta = { title: `${config.locale === 'en' ? 'Submit a demonstration' : 'Ilmoita mielenosoituksesta'} | Mielenosoitukset.fi`,
      description: config.locale === 'en'
        ? 'Submit a demonstration and help others find the event. We review every submission before it is published.'
        : 'Ilmoita mielenosoituksesta ja auta muita löytämään tapahtuma. Tarkistamme ilmoituksen ennen julkaisua.',
      canonical: `${config.origin}/submit`, robots: submission.sent || submission.conflict ? 'noindex, follow' : 'index, follow' };
    headers['Cache-Control'] = 'no-store';
    extraHead = '<link rel="stylesheet" href="/static/css/submit.css?v=7871379a9e">'
      + (assets.submit ?? '');
    const props = submitProps(config, submission);
    noscript = `<noscript>${submission.sent
      ? `<article class="submit-page"><h1>${escapeHtml(props.messages.successTitle)}</h1><p>${escapeHtml(props.messages.successBody)}</p><a href="/">${escapeHtml(props.messages.backHome)}</a></article>`
      : (submission.conflict ? `<p role="alert">${escapeHtml(props.messages.conflictTitle)}. ${escapeHtml(props.messages.errorConflictCancelled)}</p>` : '') + renderToStaticMarkup(<SubmitFallback {...props} />)}</noscript>`;
  }

  if (route.name === 'detail') {
    const related = earlyRelated(route.identifier, config, readBase);
    const loaded = await loadDetailPage(route.identifier, config, readBase);
    if (loaded.status === 'unavailable') {
      // Never answer a down backend with a page that looks fine to a crawler.
      return { status: 503, html: unavailableDocument(config.locale), headers: { 'Cache-Control': 'no-store', 'Retry-After': '30' } };
    }
    if (loaded.status === 'not-found') {
      // A signed-in visitor may still be able to preview a nonpublic event; the
      // preview workflow stays on Flask behind an explicit query flag.
      const askedForPreview = new URLSearchParams(input.search ?? '').has('preview');
      if (session.authenticated && !askedForPreview) {
        return { status: 302, html: '', redirect: `${input.path}?preview=1` };
      }
      return { status: 404, html: notFoundDocument(config.locale), headers: { 'X-Robots-Tag': 'noindex, follow' } };
    }
    // An occurrence of a public series lives on the series page, exactly like the
    // Flask redirect. A nonpublic parent leaves the occurrence standing alone.
    if (loaded.parent) {
      const parentSeries = await loadSeries(loaded.parent, config, readBase);
      if (parentSeries.status === 'ready') {
        const target = seriesPath(config, loaded.parent, loaded.slug ?? loaded.bootstrap.id);
        return { status: 301, html: '', redirect: target };
      }
    }
    const messages = detailMessages(config.locale);
    meta = loaded.meta;
    detail = await withServerEvent(loaded, config, readBase, input, related);
    jsonLd = loaded.jsonLd;
    extraHead = (assets.detail ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    if (loaded.noindex) headers['X-Robots-Tag'] = 'noindex, follow';
    noscript = `<noscript><article class="public-detail container-main-content">`
      + `<h1>${escapeHtml(loaded.heading)}</h1>`
      + `<p>${escapeHtml(meta.description)}</p>`
      + `<a href="${escapeHtml(config.urls.demonstrations)}">${escapeHtml(messages.allEvents)}</a>`
      + `</article></noscript>`;
  }

  if (route.name === 'series') {
    const loaded = await loadSeries(route.parent, config, readBase);
    if (loaded.status === 'ready' && loaded.outdated) outdatedRead = true;
    if (loaded.status === 'unavailable') {
      return { status: 503, html: unavailableDocument(config.locale), headers: { 'Cache-Control': 'no-store', 'Retry-After': '30' } };
    }
    const requested = new URLSearchParams(input.search ?? '').get('occurrence')?.trim() || null;
    if (loaded.status === 'not-found') {
      // Cards link occurrences of a public series straight here. If the series
      // became private since a card was cached, its public occurrence still
      // stands alone on its own page, as the detail route would show it.
      if (requested) {
        const standalone = await loadDetailHead(requested, config, readBase);
        if (standalone.status === 'ready') {
          return { status: 302, html: '', redirect: detailPath(config, requested) };
        }
      }
      return { status: 404, html: notFoundDocument(config.locale), headers: { 'X-Robots-Tag': 'noindex, follow' } };
    }
    let occurrences = loaded.occurrences;
    if (requested && !loaded.occurrences.some((occurrence) => occurrence.slug === requested
      || occurrence.id === requested
      || (occurrence.runningNumber !== null && String(occurrence.runningNumber) === requested))) {
      // Explicit archive/cancelled links are not limited by the chooser window.
      // The public event read must still prove membership in this exact series.
      const requestedEvent = await loadDetailHead(requested, config, readBase);
      if (requestedEvent.status === 'unavailable') {
        return { status: 503, html: unavailableDocument(config.locale), headers: { 'Cache-Control': 'no-store', 'Retry-After': '30' } };
      }
      if (requestedEvent.status === 'ready' && requestedEvent.parent === route.parent) {
        occurrences = [...occurrences, requestedEvent.occurrence];
      }
    }
    const selected = selectOccurrence(occurrences, requested);
    if (!selected) {
      // A series with no active occurrence has nothing to show, like the
      // chooser's empty state, and must stay out of the index.
      return { status: 404, html: notFoundDocument(config.locale), headers: { 'X-Robots-Tag': 'noindex, follow' } };
    }
    const related = earlyRelated(selected.id, config, readBase);
    const event = await loadDetailPage(selected.id, config, readBase);
    if (event.status === 'unavailable') {
      return { status: 503, html: unavailableDocument(config.locale), headers: { 'Cache-Control': 'no-store', 'Retry-After': '30' } };
    }
    if (event.status === 'not-found') {
      return { status: 404, html: notFoundDocument(config.locale), headers: { 'X-Robots-Tag': 'noindex, follow' } };
    }
    const messages = detailMessages(config.locale);
    const canonical = `${config.origin}${seriesPath(config, route.parent)}`;
    meta = {
      ...event.meta,
      // The series page is canonical for every occurrence, as on Flask.
      canonical,
      robots: loaded.indexable ? 'index, follow' : 'noindex, follow',
    };
    detail = { ...await withServerEvent(event, config, readBase, input, related), canonicalUrl: canonical };
    series = seriesNavigation(config, { ...loaded, occurrences }, selected.id, messages.series);
    // The occurrence lives on this page: its own path would only redirect here.
    jsonLd = { ...event.jsonLd, url: `${config.origin}${seriesPath(config, route.parent, selected.slug ?? selected.id)}` };
    extraHead = (assets.detail ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    if (!loaded.indexable) headers['X-Robots-Tag'] = 'noindex, follow';
    noscript = `<noscript><article class="public-detail container-main-content">`
      + `<h1>${escapeHtml(event.heading)}</h1>`
      + `<p>${escapeHtml(meta.description)}</p>`
      + `<a href="${escapeHtml(config.urls.demonstrations)}">${escapeHtml(messages.allEvents)}</a>`
      + `</article></noscript>`;
  }

  if ((route.name === 'detail' || route.name === 'series') && detail?.event) {
    // The essential facts are in the first response; the browser hydrates them.
    try {
      // The detail screen is a route chunk: load it first, or the render emits the Suspense fallback.
      await preloadRouteScreen(route);
      appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path} detail={detail} series={series} />);
      noscript = `<noscript><p class="container-main-content">${config.locale === 'en' ? 'This page works best with JavaScript enabled.' : 'Sivu toimii parhaiten, kun JavaScript on käytössä.'}</p></noscript>`;
    } catch (error) {
      // A render bug must not take the page down: the browser renders the body as before.
      console.error('Detail server render failed', error);
      const { event: _event, related: _related, renderedAt: _renderedAt, href: _href, ...plain } = detail;
      detail = plain;
      appMarkup = '';
    }
  }
  if (route.name === 'home') {
    home = used(await loadHomeBatch(readBase, config.locale));
    extraHead = (assets.home ?? '') + PAGE_TRANSITION_STYLESHEET;
  }
  if (calendarRoute) {
    const data = used(await calendarRead);
    const search = new URLSearchParams(input.search ?? '');
    const pageValue = search.get('page') ?? '1';
    if (!/^\d{1,4}$/.test(pageValue) || Number(pageValue) < 1 || Number(pageValue) > 5001) {
      return { status: 404, html: notFoundDocument(config.locale), headers: { 'X-Robots-Tag': 'noindex, follow' } };
    }
    calendar = { year: route.year, month: route.month, ...(route.city ? { city:route.city } : {}), data: data ?? null,
      day: route.month ? selectedDay(route, data ?? null, input.search ?? '') : 1, page: Number(pageValue) };
    // Explicit day links remain useful without JavaScript. Inline that cached
    // batch for React too, avoiding a second browser fetch. The plain month URL
    // still reads only the small summary before its first paint.
    const selectedDate = dateForDay(calendar, calendar.day);
    if (data && route.month && search.has('day')) {
      calendar.events = used(await loadListingPage(readBase, dayEventsQuery(route, selectedDate, calendar.page, config.locale)));
    } else if (data && route.month && (data.days.find(row => row.date === selectedDate)?.count ?? 0) > 0) {
      // Optional for the plain month view: a slow or failed read leaves the day to the browser, and the page still answers 200.
      const events = await within(calendarToday === selectedDate && calendarTodayRead
        ? calendarTodayRead
        : loadListingPage(readBase, dayEventsQuery(route, selectedDate, calendar.page, config.locale)), 250);
      if (events) calendar.events = used(events);
    }
    const label = route.month ? (config.locale === 'en' ? monthLabel(route, 'en') : monthName(route)) : String(route.year);
    const calendarPlaceLabel = config.locale === 'en' ? (route.city ? placePhrase(findCity(route.city), route.city, 'en') : 'in Finland') : calendarPlace(route);
    meta = { title: `${label}: ${config.locale === 'en' ? 'Demonstration calendar' : 'Mielenosoituskalenteri'}${route.city ? `, ${findCity(route.city)!.name}` : ''} | Mielenosoitukset.fi`,
      description: config.locale === 'en'
        ? `Demonstrations ${calendarPlaceLabel}, ${label}. Pick a day and see the times and places of the events.`
        : `Mielenosoitukset ${calendarPlace(route)}, ${label}. Valitse päivä ja katso tapahtumien ajat ja paikat.`,
      canonical: `${config.origin}${monthPath(route)}`, robots: !data || search.size > 0 ? 'noindex, follow' : 'index, follow' };
    const items = route.month ? (data?.days ?? []).map(row => ({ name: `${dayLabel(row.date, config.locale)}: ${row.count} ${config.locale === 'en' ? (row.count === 1 ? 'demonstration' : 'demonstrations') : row.count === 1 ? 'mielenosoitus' : 'mielenosoitusta'}`,
      url: `${config.origin}${monthPath(route)}?day=${Number(row.date.slice(8))}#calendar-agenda` }))
      : Array.from({length:12},(_,index)=>({ name:config.locale === 'en' ? monthLabel({...route,month:index+1}, 'en') : monthName({...route,month:index+1}), url:`${config.origin}${monthPath({...route,month:index+1})}` }));
    jsonLd = discoveryStructuredData(meta, items);
    extraHead = ((route.month ? assets.calendar : assets.calendarYear) ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    noscript = `<noscript>${renderToStaticMarkup(<CalendarFallback calendar={calendar} config={config} />)}</noscript>`;
    if (!data || calendar.events === null) { status = 503; headers['Retry-After'] = '30'; headers['X-Robots-Tag'] = 'noindex, follow'; }
    // The browser hydrates on the same test (client.tsx, App.tsx): a month with data and no failed day read.
    else if (route.name === 'calendar') {
      // The month and the selected day render on the server, so a day link's fragment scroll lands on the final layout.
      // Card links resolve against the public origin; the render is synchronous, so setting it here cannot leak between requests.
      (globalThis as { __MOSO_ORIGIN__?: string }).__MOSO_ORIGIN__ = config.origin;
      appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
        serverPage={<CalendarScreen calendar={calendar} config={config} session={session} />} />);
      // The rendered month, its day links and the agenda work without JavaScript, so the
      // fallback copy would only repeat them.
      noscript = '';
    }
  }
  if (route.name === 'cities') {
    cities = used(await citiesRead);
    const filters = new URLSearchParams(input.search ?? '');
    meta = citiesMeta(config, cities, Boolean(filters.get('q') || filters.get('today')));
    const items = cityItems(config, cities);
    jsonLd = discoveryStructuredData(meta, items);
    extraHead = (assets.cities ?? '') + `<link rel="stylesheet" href="${DETAIL_STYLESHEET}">`;
    const en = config.locale === 'en';
    noscript = `<noscript><article class="container-main-content"><p>${en ? 'This page works best with JavaScript enabled.' : 'Sivu toimii parhaiten, kun JavaScript on käytössä.'}</p><h1>${en ? 'Cities' : 'Kaupungit'}</h1><p>${escapeHtml(meta.description)}</p>`
      + `<a href="/mielenosoitukset-tanaan">${en ? 'Demonstrations today' : 'Mielenosoitukset tänään'}</a>`
      + renderToStaticMarkup(<CityDirectory cities={cities?.cities ?? []} />)
      + `<a href="/demonstrations">${en ? 'All demonstrations' : 'Kaikki mielenosoitukset'}</a></article></noscript>`;
    if (!cities) { status = 503; headers['Retry-After'] = '30'; headers['X-Robots-Tag'] = 'noindex, follow'; }
    // Unfiltered directory only: filters live in the query string, which the server render does not read.
    if (cities && !input.search) {
      appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
        serverPage={<CitiesPage initialData={cities} endpoint={`${config.apiBase}/cities`} locale={config.locale} />} />);
    }
  }
  if (route.name === 'today') {
    const todayRoute = { name: 'listing', scope: route.value ? 'city-today' : 'today', value: route.value } as const;
    const query = listingQuery(todayRoute, input.search ?? '', config.locale);
    listing = { query: input.search ?? '', page: used(await loadListingPage(readBase, query)) };
    meta = todayMeta(config, route.value);
    const items = todayItems(config, listing.page);
    jsonLd = discoveryStructuredData(meta, items);
    extraHead = assets.today ?? '';
    noscript = `<noscript><article class="container-main-content"><h1>${escapeHtml(meta.title.split(' | ')[0])}</h1>`
      + `<p>${escapeHtml(dayLabel(listing.page?.day ?? helsinkiDay()))}</p><p>${escapeHtml(meta.description)}</p><ul>`
      + items.map((item, index) => {
        const event = listing?.page?.results[index];
        const details = [event?.cancelled ? (config.locale === 'en' ? 'Cancelled' : 'Peruttu') : '', event?.start_time, event?.city, event?.address].filter(Boolean).join(' · ');
        return `<li><a href="${escapeHtml(item.url)}">${escapeHtml(item.name)}</a> ${escapeHtml(details)}</li>`;
      }).join('')
      + `</ul><a href="/demonstrations">${config.locale === 'en' ? 'All demonstrations' : 'Kaikki mielenosoitukset'}</a></article></noscript>`;
    if (!listing.page) { status = 503; meta.robots = 'noindex, follow'; headers['Retry-After'] = '30'; headers['X-Robots-Tag'] = 'noindex, follow'; }
    else {
      // Today's events render on the server like the listing pages, so they paint before the bundle runs.
      // Card links resolve against the public origin; the render is synchronous, so setting it here cannot leak between requests.
      (globalThis as { __MOSO_ORIGIN__?: string }).__MOSO_ORIGIN__ = config.origin;
      appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
        serverPage={<TodayScreen city={route.value} listing={listing} config={config} session={session} />} />);
      // The events are already in the HTML, so the no-JavaScript list would repeat them.
      noscript = `<noscript><p class="container-main-content">${config.locale === 'en' ? 'Search and filters need JavaScript.' : 'Haku ja suodattimet toimivat JavaScriptillä.'} `
        + `<a href="/calendar/">${config.locale === 'en' ? 'Calendar' : 'Kalenteri'}</a></p></noscript>`;
    }
  }
  if (route.name === 'listing') {
    const props = listingProps(route, config, session);
    const query = listingQuery(route, input.search ?? '', config.locale);
    const recruitingCity = route.scope === 'city' ? findCity(route.value!)?.key : undefined;
    const [pageRead, cityAdminStatus] = await Promise.all([
      loadListingPage(readBase, query),
      recruitingCity ? loadCityAdminStatus(readBase, recruitingCity) : Promise.resolve(undefined),
    ]);
    listing = { query: input.search ?? '', page: used(pageRead), ...(cityAdminStatus ? { cityAdminStatus } : {}) };
    meta = { title: `${props.title} | Mielenosoitukset.fi`, description: props.title,
      canonical: `${config.origin}${input.path}`, robots: 'index, follow' };
    extraHead = '<link rel="stylesheet" href="/static/vendor/flatpickr/4.6.13/flatpickr.min.css">'
      + PAGE_TRANSITION_STYLESHEET + (assets.listing ?? '');
    noscript = `<noscript><p class="container-main-content">${config.locale === 'en' ? 'Search and filters need JavaScript.' : 'Haku ja suodattimet toimivat JavaScriptillä.'} `
      + `<a href="${escapeHtml(props.rssUrl!)}">RSS</a> · <a href="/calendar/">${config.locale === 'en' ? 'Calendar' : 'Kalenteri'}</a></p></noscript>`;    // Render the first page of results on the server so the document paints before the bundle runs.
    // Card links resolve against the public origin; the render is synchronous, so setting it here cannot leak between requests.
    (globalThis as { __MOSO_ORIGIN__?: string }).__MOSO_ORIGIN__ = config.origin;
    appMarkup = renderToString(<App config={config} session={session} route={route} path={input.path}
      serverPage={<ListingScreen route={route} config={config} session={session} listing={listing} />} />);
  }
  if (route.name === 'pride') {
    const query = listingQuery(prideRoute, input.search ?? '', config.locale);
    const prideCopy = prideCopyFor(config.locale);
    const prideText = prideTextFor(config.locale);
    listing = { query: input.search ?? '', page: used(await loadListingPage(readBase, query)) };
    meta = { title: `${prideCopy.title} | Mielenosoitukset.fi`, description: prideCopy.lead,
      canonical: `${config.origin}${config.urls.pride}`, robots: input.search ? 'noindex, follow' : 'index, follow' };
    extraHead = '<link rel="stylesheet" href="/static/vendor/flatpickr/4.6.13/flatpickr.min.css">'
      + '<link rel="stylesheet" href="/static/leaflet/leaflet.css">'
      + '<link rel="stylesheet" href="/static/css/pride.css?v=44594e327e">'
      + '<script src="/static/leaflet/leaflet.js" defer></script>'
      + (assets.pride ?? '');
    const prideProps = listingProps(prideRoute, config, session);
    const pridePage = listing.page;
    const pageLink = (page: number) => {
      const params = new URLSearchParams(input.search ?? '');
      params.set('page', String(page));
      return `${config.urls.pride}?${params}#demos`;
    };
    const filtered = [...new URLSearchParams(input.search ?? '').keys()].some(key => key !== 'page');
    const prideSeparator = '<span aria-hidden="true">·</span>';
    const pager = [
      pridePage && pridePage.page > 1 ? `<a href="${escapeHtml(pageLink(pridePage.page - 1))}">${escapeHtml(prideProps.messages.previous)}</a>` : '',
      pridePage && pridePage.page < pridePage.total_pages ? `<a href="${escapeHtml(pageLink(pridePage.page + 1))}">${escapeHtml(prideProps.messages.loadMore)}</a>` : '',
    ].filter(Boolean).join(prideSeparator);
    noscript = `<noscript><article class="container-main-content pride-noscript"><h1>${escapeHtml(prideCopy.title)}</h1>`
      + `<p>${escapeHtml(prideText.noscript)}</p>`
      + `<p>${escapeHtml(prideCopy.lead)}</p><section id="demos"><h2>${escapeHtml(prideText.listTitle)}</h2>`
      + (pridePage?.total
        ? `<p>${escapeHtml(prideProps.messages.summary.replace('__START__', String(pridePage.result_start))
          .replace('__END__', String(pridePage.result_end)).replace('__COUNT__', String(pridePage.total)))}</p>`
        : filtered
          ? `<p>${escapeHtml(prideProps.messages.emptyTitle)}. ${escapeHtml(prideProps.messages.filteredEmpty)}</p><p class="pride-noscript__links"><a href="${escapeHtml(config.urls.pride)}#demos">${escapeHtml(prideProps.messages.clearFilters)}</a></p>`
          : `<p>${escapeHtml(prideCopy.empty)}</p>`)
      + '<ul>'
      + todayItems(config, pridePage).map((item, index) => {
        const event = pridePage?.results[index];
        const details = [event?.cancelled ? prideText.cancelled : '', event?.date_display ?? event?.date, event?.city].filter(Boolean).join(' · ');
        return `<li><a href="${escapeHtml(item.url)}">${escapeHtml(item.name)}</a> ${escapeHtml(details)}</li>`;
      }).join('')
      + `</ul>${pager ? `<p class="pride-noscript__links">${pager}</p>` : ''}`
      + `<p class="pride-noscript__links"><a href="${escapeHtml(prideProps.rssUrl!)}">RSS</a>${prideSeparator}<a href="/demonstrations">${escapeHtml(prideText.all)}</a></p></section>`
      + renderToStaticMarkup(<PrideDetails submitUrl={config.urls.submit} locale={config.locale} />)
      + '</article></noscript>';
  }
  if (route.name === 'organization') {
    const loaded = await organizationRead!;
    if (loaded.status === 'not-found') {
      return { status: 302, html: '', redirect: config.urls.home };
    }
    if (loaded.status === 'unavailable') {
      return { status: 503, html: unavailableDocument(config.locale), headers: { 'Retry-After': '30' } };
    }
    const profile = loaded.profile;
    const query = listingQuery({ name: 'listing', scope: 'organization', value: route.id }, input.search ?? '', config.locale);
    organization = { profile, listing: { query: input.search ?? '', page: used(await loadListingPage(readBase, query)) } };
    meta = { title: `${profile.name} - ${config.locale === 'en' ? 'Details' : 'Tiedot'} | Mielenosoitukset.fi`,
      description: profile.description.slice(0, 200) || (config.locale === 'en' ? `${profile.name}: organization details and demonstrations.` : `${profile.name}: organisaation tiedot ja mielenosoitukset.`),
      canonical: `${config.origin}/organization/${profile._id}`, robots: 'index, follow',
      image: profile.logo ? new URL(profile.logo, config.origin).href : null };
    jsonLd = { '@context': 'https://schema.org', '@type': 'Organization', name: profile.name,
      description: profile.description, url: meta.canonical,
      ...(meta.image ? { logo: meta.image } : {}),
      sameAs: Object.values(profile.social_media_links).filter(url => /^https?:\/\//i.test(url)) };
    extraHead = '<link rel="stylesheet" href="/static/vendor/flatpickr/4.6.13/flatpickr.min.css">'
      + (assets.organization ?? '');
    noscript = `<noscript><article class="container-main-content"><h1>${escapeHtml(profile.name)}</h1>`
      + `<p>${escapeHtml(profile.description)}</p>`
      + (profile.website ? `<p><a href="${escapeHtml(profile.website)}">${config.locale === 'en' ? 'Website' : 'Verkkosivut'}</a></p>` : '')
      + (profile.email ? `<p><a href="mailto:${escapeHtml(profile.email)}">${escapeHtml(profile.email)}</a></p>` : '')
      + `<a href="/demonstrations">${config.locale === 'en' ? 'All demonstrations' : 'Kaikki mielenosoitukset'}</a></article></noscript>`;
  }
  // The fundraising bar: its stylesheet, plus the pre-paint script that hides it for visitors who dismissed it.
  const barMilestoneNow = route.name === 'fundraising' ? null : barMilestone(session.fundraisingBar);
  const barHead = barMilestoneNow ? BAR_STYLESHEET + dismissScript(barMilestoneNow) : '';
  const url = `${config.origin}${input.path === '/' ? '/' : input.path}`;
  const bootstrap = serialize({ config, session, path: input.path, route, ...(today ? { today } : {}),
    ...(fundraisingData ? { fundraising: route.name === 'campaign' || fundraisingExtras(fundraisingData, today).pre_launch ? withoutAccount(fundraisingData) : fundraisingData } : {}),
    ...(campaignVisible !== undefined ? { campaignVisible } : {}),
    ...(organizationFill ? { organizationFill } : {}),
    ...(suggestionDemo ? { suggestionDemo } : {}),
    ...(cancelLink ? { cancelLink } : {}),
    ...(orgInvite ? { orgInvite } : {}),
    ...(profile ? { profile } : {}),
    ...(route.name === 'status' ? { serviceStatus } : {}),
    ...(detail ? { detail } : {}), ...(series ? { series } : {}), ...(home ? { home } : {}),
    ...(listing ? { listing } : {}), ...(organization ? { organization } : {}), ...(cities !== undefined ? { cities } : {}),
    ...(submission ? { submission } : {}), ...(calendar ? { calendar } : {}) });
  const html = `<!DOCTYPE html>
<html lang="${escapeHtml(config.locale)}">
<head>
${headMarkup({
    title: meta.title, description: meta.description, robots: meta.robots,
    canonical: meta.canonical, url, origin: config.origin, locale: config.locale,
    assets: assets.head, image: meta.image ?? null, jsonLd, extraHead: extraHead + barHead,
    siteAnalyticsEnabled: session.siteAnalyticsEnabled,
  })}
</head>
<body>
<div id="app">${appMarkup}</div>
${noscript}
<script type="application/json" id="app-bootstrap">${bootstrap}</script>
${assets.scripts}
</body>
</html>`;
  if (outdatedRead) headers['Cache-Control'] = 'no-store';
  const edge = edgeCandidate({ route, status, headers, session, sessionCookie: Boolean(sessionCookie),
    privateRead: contactForm, doNotTrack: Boolean(input.doNotTrack), search: input.search,
    headOnly: Boolean(input.headOnly), detailId: detail?.id });
  return { status, html, headers, ...(edge ? { edge } : {}) };
}
