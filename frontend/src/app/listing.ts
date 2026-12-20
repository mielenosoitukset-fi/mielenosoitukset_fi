import { cityCatalog, findCity, placePhrase } from './cities';
import type { ListingMessages, ListingProps, Page } from '../components/listings/types';
import type { AppConfig, AppLocale } from './config';
import type { SessionSummary } from './session';
import { cacheGeneration, noRead, pendingReads, sentNoStore, settleRead, ttlCache, type ApiRead } from './server-cache';
import { listingQuery as parseQuery } from '../components/listings/query';

export type ListingRoute = { name: 'listing'; scope: 'all' | 'city' | 'tag' | 'organization' | 'today' | 'city-today'; value?: string };
export type CityAdminStatus = 'none' | 'single' | 'team' | 'national';
export type ListingBootstrap = { query: string; page: Page | null; cityAdminStatus?: CityAdminStatus };
const cities = cityCatalog.map(city => city.name);

export function listingFixed(route: ListingRoute): Record<string, string> {
  if (route.scope === 'today') return { today: 'true' };
  if (route.scope === 'city-today') return { today: 'true', city: findCity(route.value!)?.name ?? route.value! };
  if (route.scope === 'organization') return { organization_id: route.value! };
  if (route.scope === 'tag') return { tag: route.value! };
  if (route.scope === 'city') {
    const value = route.value!;
    return { city: findCity(value)?.name ?? `${value.charAt(0).toLocaleUpperCase('fi')}${value.slice(1).toLocaleLowerCase('fi')}` };
  }
  return {};
}

const fi: ListingMessages = {
  search: 'Hae mielenosoituksia', searchPlaceholder: 'Hae mielenosoituksia…', city: 'Kaupunki',
  location: 'Sijainti', startDate: 'Alkupäivä (pp.kk.vvvv)', endDate: 'Loppupäivä (pp.kk.vvvv)',
  dateError: 'Valitse kelvollinen päivämääräväli tulevaisuudesta', year: 'Vuosi', month: 'Kuukausi',
  submitSearch: 'Hae', removeFilter: 'Poista suodatin', loading: 'Ladataan mielenosoituksia…',
  loadMore: 'Näytä lisää', loadingMore: 'Ladataan…', previous: 'Edellinen',
  summary: 'Näytetään mielenosoitukset __START__–__END__ (yhteensä __COUNT__).',
  loadError: 'Mielenosoitusten lataaminen epäonnistui. Yritä uudelleen.', retry: 'Yritä uudelleen',
  emptyTitle: 'Ei löytynyt mielenosoituksia', empty: 'Tällä hetkellä ei ole mielenosoituksia. Tarkista myöhemmin.',
  filteredEmpty: 'Kokeile poistaa suodattimia tai hakea toisella sanalla.',
  filters: 'Suodattimet', clearFilters: 'Poista suodattimet', submitEvent: 'Ilmoita uusi mielenosoitus', cancelled: 'Peruttu', today: 'Tänään',
  startingFrom: 'alkaen', endTime: 'Päättymisaika', loginPrompt: 'Kirjaudu sisään käyttääksesi sosiaalisia toimintoja',
  attendingSuffix: 'osallistuu', loadingFriends: 'Ladataan kavereita…', invite: 'Kutsu kavereita',
  allEvents: 'Kaikki mielenosoitukset', calendar: 'Kalenteri', results: 'Hakutulokset',
};

const en: ListingMessages = {
  search: 'Search demonstrations', searchPlaceholder: 'Search demonstrations…', city: 'City',
  location: 'Location', startDate: 'Start (dd.mm.yyyy)', endDate: 'End (dd.mm.yyyy)',
  dateError: 'Choose a valid date range in the future', year: 'Year', month: 'Month',
  submitSearch: 'Search', removeFilter: 'Remove filter', loading: 'Loading demonstrations…',
  loadMore: 'Show more', loadingMore: 'Loading…', previous: 'Previous',
  summary: 'Showing demonstrations __START__–__END__ (__COUNT__ in total).',
  loadError: 'Could not load demonstrations. Please try again.', retry: 'Try again',
  emptyTitle: 'No demonstrations found', empty: 'There are no demonstrations right now. Check back later.',
  filteredEmpty: 'Try removing filters or searching with a different word.',
  filters: 'Filters', clearFilters: 'Clear filters', submitEvent: 'Submit a new demonstration', cancelled: 'Cancelled', today: 'Today',
  startingFrom: 'onwards', endTime: 'Ends at', loginPrompt: 'Sign in to use social features',
  attendingSuffix: 'is attending', loadingFriends: 'Loading friends…', invite: 'Invite friends',
  allEvents: 'All demonstrations', calendar: 'Calendar', results: 'Search results',
};

/** Swedish stays Finnish until human translators supply it. */
const messages: Record<AppLocale, ListingMessages> = { fi, en, sv: fi };

/** Titles and empty-state copy that depend on the route. Finnish is the source; sv inherits it. */
const routeCopy = {
  fi: {
    todayIn: (place: string) => `Mielenosoitukset ${place} tänään`, finland: 'Suomessa',
    tag: (tag: string) => `#${tag}: Mielenosoitukset`, city: (city: string) => `${city}: Mielenosoitukset`,
    organization: 'Mielenosoitukset', all: 'Tulevat mielenosoitukset', coverAlt: 'Tagin kansikuva',
    tagEmpty: 'Tällä tagilla ei ole näkyvillä olevia mielenosoituksia.',
    todayEmptyTitle: 'Ei mielenosoituksia tänään',
    todayEmpty: 'Tälle päivälle ei ole ilmoitettu mielenosoituksia. Katso myös tulevat tapahtumat.',
    orgEmptyTitle: 'Ei tulevia mielenosoituksia', orgEmpty: 'Tämä järjestäjä ei ole vielä ilmoittanut tulevia mielenosoituksia.',
  },
  en: {
    todayIn: (place: string) => `Demonstrations ${place} today`, finland: 'in Finland',
    tag: (tag: string) => `Demonstrations tagged #${tag}`, city: (city: string) => `Demonstrations in ${city}`,
    organization: 'Demonstrations', all: 'Upcoming demonstrations', coverAlt: 'Tag cover image',
    tagEmpty: 'There are no visible demonstrations with this tag.',
    todayEmptyTitle: 'No demonstrations today',
    todayEmpty: 'No demonstrations have been announced for this day. See upcoming demonstrations too.',
    orgEmptyTitle: 'No upcoming demonstrations', orgEmpty: 'This organizer has not announced any upcoming demonstrations yet.',
  },
};

export function listingProps(route: ListingRoute, config: AppConfig, session: SessionSummary): ListingProps {
  const fixed = listingFixed(route);
  const today = route.scope === 'today' || route.scope === 'city-today';
  const copy = routeCopy[config.locale === 'en' ? 'en' : 'fi'];
  const title = today ? copy.todayIn(route.scope === 'city-today' ? placePhrase(findCity(route.value!), fixed.city, config.locale) : copy.finland)
    : route.scope === 'tag' ? copy.tag(route.value!)
    : route.scope === 'city' ? copy.city(fixed.city)
      : route.scope === 'organization' ? copy.organization : copy.all;
  const feed = new URLSearchParams(fixed).toString();
  return {
    title, locale: config.locale, fixed, cities, authenticated: session.authenticated,
    endpoint: `${config.apiBase}/demonstrations`, attendanceEndpoint: config.urls.attendance,
    allEventsUrl: config.urls.demonstrations, submitUrl: config.urls.submit,
    rssUrl: route.scope === 'organization' || today ? null : `${config.urls.rss}${feed ? `?${feed}` : ''}`,
    calendarUrl: (route.scope === 'city' || route.scope === 'city-today') && findCity(route.value!)
      ? `/city/${findCity(route.value!)!.key}/calendar/` : route.scope === 'all' || route.scope === 'today' ? '/calendar/' : undefined,
    headingLevel: route.scope === 'organization' ? 2 : 1,
    detailUrl: config.urls.detail, seriesUrl: config.urls.series, tagUrl: config.urls.tag,
    cover: null, coverAlt: copy.coverAlt,
    messages: { ...messages[config.locale] ?? fi, ...(route.scope === 'tag' ? { empty: copy.tagEmpty } : {}),
      ...(today ? { emptyTitle: copy.todayEmptyTitle, empty: copy.todayEmpty } : {}),
      ...(route.scope === 'organization' ? { emptyTitle: copy.orgEmptyTitle, empty: copy.orgEmpty } : {}) },
  };
}

export function listingQuery(route: ListingRoute, search: string, locale: string): string {
  const { params, page } = parseQuery(search, listingFixed(route));
  const query = new URLSearchParams(Object.entries({ ...params, page }).map(([key, value]) => [key, String(value)]));
  query.set('lang', locale);
  query.sort();
  return query.toString();
}

export function validListingPage(value: unknown): value is Page {
  if (!value || typeof value !== 'object') return false;
  const data = value as Page;
  return Number.isSafeInteger(data.page) && data.page >= 1
    && Number.isSafeInteger(data.per_page) && data.per_page >= 1 && data.per_page <= 100
    && Number.isSafeInteger(data.total) && data.total >= 0
    && Number.isSafeInteger(data.total_pages) && data.total_pages >= 1
    && Number.isSafeInteger(data.result_start) && Number.isSafeInteger(data.result_end)
    && Array.isArray(data.results) && data.results.length <= data.per_page
    && data.results.every(row => row && typeof row._id === 'string' && typeof row.title === 'string');
}

const pages = ttlCache<Page>(30_000, 64);
const pending = pendingReads<Promise<ApiRead<Page>>>();

/** Successful public batches only; private header state never enters this cache. */
/** Whether a city still needs city admins. Only the coverage band is public. */
// The coverage band (none, single, team, national) is public and says nothing
// about a single demonstration, so a short in-process copy is safe. Only answers
// read successfully are kept, one read serves concurrent visitors, and the Go
// API's cache clear empties it with the others.
const CITY_ADMIN_STATUS_TTL_MS = 60_000;
const cityAdminStatuses = ttlCache<CityAdminStatus>(CITY_ADMIN_STATUS_TTL_MS, 64);
const cityAdminStatusPending = pendingReads<Promise<CityAdminStatus | undefined>>();

export function loadCityAdminStatus(readBase: string, cityKey: string): Promise<CityAdminStatus | undefined> {
  const key = `${readBase}\n${cityKey}`;
  const cached = cityAdminStatuses.get(key);
  if (cached) return Promise.resolve(cached);
  const running = cityAdminStatusPending.get(key);
  if (running) return running;
  const since = cacheGeneration();
  const promise: Promise<CityAdminStatus | undefined> = (async (): Promise<CityAdminStatus | undefined> => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 800);
    try {
      const response = await fetch(`${readBase}/cities/${encodeURIComponent(cityKey)}/admin-status`, {
        signal: controller.signal, credentials: 'omit', headers: { Accept: 'application/json' },
      });
      if (!response.ok) return undefined;
      const status = (await response.json() as { status?: unknown }).status;
      if (status !== 'none' && status !== 'single' && status !== 'team' && status !== 'national') return undefined;
      // An answer the API marked no-store may predate the latest change: used once, never kept.
      if (!sentNoStore(response)) cityAdminStatuses.set(key, status, since);
      return status;
    } catch {
      return undefined;
    } finally {
      clearTimeout(timer);
    }
  })().finally(() => { settleRead(cityAdminStatusPending, key, promise); });
  cityAdminStatusPending.set(key, promise);
  return promise;
}

/** One listing page; `outdated` when the API answered with `no-store` (see ApiRead). */
export async function loadListingPage(readBase: string, query: string): Promise<ApiRead<Page>> {
  if (query.length > 4096) return noRead();
  const day = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki' }).format(new Date());
  const key = `${readBase}\n${day}\n${query}`;
  const cached = pages.get(key);
  if (cached) return { data: cached, outdated: false };
  if (pending.has(key)) return pending.get(key)!;
  // Do not grow an unbounded queue of arbitrary search combinations.
  if (pending.size >= 16) return noRead();
  const since = cacheGeneration();
  const promise: Promise<ApiRead<Page>> = (async (): Promise<ApiRead<Page>> => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1200);
    try {
      const response = await fetch(`${readBase}/demonstrations?${query}`, {
        signal: controller.signal, credentials: 'omit', headers: { Accept: 'application/json' },
      });
      if (!response.ok) return noRead();
      const data: unknown = await response.json();
      if (!validListingPage(data)) return noRead();
      const outdated = sentNoStore(response);
      if (!outdated) pages.set(key, data, since);
      return { data, outdated };
    } catch { return noRead(); }
    finally { clearTimeout(timer); }
  })().finally(() => settleRead(pending, key, promise));
  pending.set(key, promise);
  return promise;
}
