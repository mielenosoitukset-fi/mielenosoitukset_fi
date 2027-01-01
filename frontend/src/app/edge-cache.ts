/**
 * Which public documents may be cached at the edge
 * (docs/performance/velocity/html-edge-cache.md).
 *
 * Off unless the host runs with EDGE_HTML_CACHE=on, and then only effective
 * once the Cloudflare rule in deploy/cloudflare/public-html-cache-rule.json is
 * enabled. Both must agree: the host marks a response with
 * Cloudflare-CDN-Cache-Control and Cache-Tag only when it is provably the same
 * for every anonymous visitor, and the rule caches only responses so marked.
 * Browsers keep `Cache-Control: no-store`. Pages that are not marked still carry
 * the general Cache-Tag values (frontend/server.mjs), so purges reach every page.
 */
import type { AppRoute } from './routes';
import type { SessionSummary } from './session';

/** `events` pages list or show demonstrations; `info` pages are static text. */
export type EdgeFamily = 'events' | 'detail' | 'info';

/**
 * Every route is classified here, so a new route fails to compile until it is.
 * `null` is never cacheable: forms with per-visitor tokens, account and
 * authentication pages, tokens in the path, and pages that read the session
 * for their content.
 */
const EDGE_ROUTES: Record<AppRoute['name'], EdgeFamily | null> = {
  home: 'events',
  listing: 'events',
  today: 'events',
  calendar: 'events',
  'calendar-year': 'events',
  cities: 'events',
  organization: 'events',
  detail: 'detail',
  information: 'info',
  // A series page shows one occurrence (a demonstration) and the series' other
  // occurrences, all watched like any demonstration. The parent's moderation
  // flags in recu_demos are part of the Go API's change fingerprint, so hiding,
  // rejecting or unapproving a series also purges html-events.
  series: 'detail',
  pride: null,
  status: null,
  submit: null,
  'god-auth': null,
  contact: null,
  follow: null,
  'city-admin': null,
  'org-request': null,
  'org-request-status': null,
  'org-recovery': null,
  'api-docs': null,
  campaign: null,
  fundraising: null,
  'organization-fill': null,
  'suggest-change': null,
  'cancel-link': null,
  'volunteer-confirm': null,
  'email-confirm': null,
  'org-invite': null,
  developer: null,
  profile: null,
  'account-settings': null,
  notifications: null,
  'password-reset-request': null,
  login: null,
  register: null,
  'forced-password': null,
  'forced-identity': null,
  'register-next-steps': null,
  logout: null,
  'password-reset': null,
  'case-answer': null,
};

export function edgeFamily(route: AppRoute): EdgeFamily | null {
  // The translation page offers signed-in visitors a session-bound form.
  if (route.name === 'information' && route.page === 'translations') return null;
  return EDGE_ROUTES[route.name] ?? null;
}

/** Query parameters that never change the page; anything else is not cacheable. */
const TRACKING_PARAMETER = /^(utm_[a-z_]+|fbclid|gclid|msclkid)$/;

export function onlyTrackingQuery(search: string | undefined, allowed: ReadonlySet<string> = NO_PARAMETERS): boolean {
  const query = new URLSearchParams(search ?? '');
  const seen = new Set<string>();
  for (const key of query.keys()) {
    if (TRACKING_PARAMETER.test(key)) continue;
    // One value per allowed parameter: a repeated key could select another occurrence.
    if (!allowed.has(key) || seen.has(key)) return false;
    seen.add(key);
  }
  return true;
}

const NO_PARAMETERS: ReadonlySet<string> = new Set();
/** A series page chooses its occurrence with ?occurrence=; nothing else changes it. */
const SERIES_PARAMETERS: ReadonlySet<string> = new Set(['occurrence']);

/** Response headers an eligible page may carry; anything else makes it ineligible. */
const ALLOWED_HEADERS = new Set(['x-robots-tag']);

export type EdgeCandidate = { family: EdgeFamily; tags: string[] };

export type EdgeFacts = {
  route: AppRoute;
  status: number;
  headers: Record<string, string | string[]>;
  session: SessionSummary;
  /** The request carried Flask's session cookie. */
  sessionCookie: boolean;
  /** The render made a per-visitor session read (contact form and similar). */
  privateRead: boolean;
  doNotTrack: boolean;
  search: string | undefined;
  headOnly: boolean;
  /** Canonical demonstration id of a detail page. */
  detailId?: string;
};

/** The page-level half of the decision; the host adds the request-level checks. */
export function edgeCandidate(facts: EdgeFacts): EdgeCandidate | undefined {
  const family = edgeFamily(facts.route);
  if (!family || facts.status !== 200 || facts.headOnly) return undefined;
  if (facts.sessionCookie || facts.privateRead || facts.doNotTrack) return undefined;
  if (facts.session.authenticated || facts.session.unverified) return undefined;
  if (!onlyTrackingQuery(facts.search, facts.route.name === 'series' ? SERIES_PARAMETERS : NO_PARAMETERS)) return undefined;
  for (const name of Object.keys(facts.headers)) if (!ALLOWED_HEADERS.has(name.toLowerCase())) return undefined;
  const tags = ['html'];
  if (family === 'info') tags.push('html-info');
  else tags.push('html-events');
  if (family === 'detail') {
    if (!facts.detailId || !/^[a-f\d]{24}$/i.test(facts.detailId)) return undefined;
    tags.push(`html-demo-${facts.detailId.toLowerCase()}`);
  }
  return { family, tags };
}

/** Seconds until the next Helsinki midnight: day-bound pages never cross it. */
export function secondsToHelsinkiMidnight(now = new Date()): number {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Helsinki', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).formatToParts(now);
  const value = (type: string) => Number(parts.find((part) => part.type === type)?.value ?? '0');
  const elapsed = value('hour') * 3600 + value('minute') * 60 + value('second');
  return Math.max(0, 86_400 - elapsed);
}

export const EDGE_TTL_DEFAULT_SECONDS = 300;
/**
 * Hard cap, whatever EDGE_HTML_TTL says. It is the backstop if every purge
 * fails: a cancelled or withdrawn demonstration can then stay on an edge copy
 * for at most this long (plus the host's own 60 s cache). Every change still
 * purges at once. Raised from 60 s by maintainer decision on 2026-12-20
 * (docs/decisions.md); raising it again needs another one.
 */
export const EDGE_TTL_MAX_SECONDS = 300;

/**
 * Edge lifetime for one response: the configured seconds (default and
 * maximum 300), never past Helsinki midnight. Below 1 second nothing is cached.
 */
export function edgeTtl(configured: string | undefined, now = new Date()): number {
  const parsed = Number.parseInt(configured ?? '', 10);
  const base = Number.isFinite(parsed) && parsed > 0 ? Math.min(parsed, EDGE_TTL_MAX_SECONDS) : EDGE_TTL_DEFAULT_SECONDS;
  return Math.min(base, secondsToHelsinkiMidnight(now));
}

/**
 * Headers for an eligible response, or none. Every request-level condition is
 * checked again here so the page decision alone can never cache a response.
 */
export function edgeHeaders(options: {
  enabled: boolean;
  method: string | undefined;
  candidate: EdgeCandidate | undefined;
  status: number;
  sessionCookie: boolean;
  doNotTrack: boolean;
  publicUnavailable: boolean;
  responseHeaders: Record<string, string | string[]> | undefined;
  ttlSetting: string | undefined;
  now?: Date;
}): Record<string, string> {
  const { candidate } = options;
  if (!options.enabled || !candidate || options.method !== 'GET' || options.status !== 200) return {};
  if (options.sessionCookie || options.doNotTrack || options.publicUnavailable) return {};
  for (const name of Object.keys(options.responseHeaders ?? {})) {
    if (name.toLowerCase() === 'set-cookie' || name.toLowerCase() === 'cache-control') return {};
  }
  const ttl = edgeTtl(options.ttlSetting, options.now);
  if (ttl < 1) return {};
  return { 'Cloudflare-CDN-Cache-Control': `max-age=${ttl}`, 'Cache-Tag': candidate.tags.join(',') };
}
