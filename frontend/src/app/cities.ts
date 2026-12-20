import catalogJSON from '../../../go-api/city_catalog.json?raw';
import { cacheGeneration, noRead, pendingReads, sentNoStore, settleRead, ttlCache, type ApiRead } from './server-cache';
import type { AppLocale } from './config';

type CatalogCity = { key: string; name: string; phrase: string; default_enabled: boolean };
export type CitySummary = { key: string; name: string; phrase: string; demo_count: number; today_count: number; upcoming_count: number };
export type CitiesData = { day: string; cities: CitySummary[] };
export const cityCatalog: CatalogCity[] = JSON.parse(catalogJSON);
const byKey = new Map(cityCatalog.map(city => [city.key, city]));

export const cityKey = (value: string) => value.trim().normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
  .toLocaleLowerCase('fi').replace(/_/g, '-').split(/\s+/).join('-');
export const findCity = (value: string) => byKey.get(cityKey(value));
export const helsinkiDay = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki' }).format(new Date());
/** Intl tag for dates and month names; Swedish keeps the Finnish formatting until it has copy. */
export const intlLocale = (locale: AppLocale | string = 'fi') => locale === 'en' ? 'en-GB' : 'fi-FI';
export const dayLabel = (day: string, locale: AppLocale | string = 'fi') => new Intl.DateTimeFormat(intlLocale(locale), { dateStyle: 'long', timeZone: 'Europe/Helsinki' }).format(new Date(`${day}T12:00:00Z`));
export const monthLabel = ({ year, month }: { year: number; month: number }, locale: AppLocale | string = 'fi') =>
  new Intl.DateTimeFormat(intlLocale(locale), { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(Date.UTC(year, month - 1, 1)));
/** "Helsingissä" / "in Helsinki": the Finnish locative comes from the catalog, English has no inflection. */
export const placePhrase = (city: CatalogCity | undefined, fallback: string, locale: AppLocale | string = 'fi') =>
  locale === 'en' ? `in ${city?.name ?? fallback}` : city?.phrase ?? fallback;

export function groupCities(cities: CitySummary[]) {
  const groups = new Map<string, CitySummary[]>();
  for (const city of [...cities].sort((first, second) => first.name.localeCompare(second.name, 'fi'))) {
    const letter = city.name.charAt(0).toLocaleUpperCase('fi');
    const group = groups.get(letter);
    if (group) group.push(city);
    else groups.set(letter, [city]);
  }
  return [...groups].map(([letter, cities]) => ({ letter, cities }));
}

/** Only explicit public fields reach the host's bootstrap document. */
export function readCities(value: unknown): CitiesData | null {
  if (!value || typeof value !== 'object') return null;
  const data = value as CitiesData;
  if (typeof data.day !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(data.day)
    || !Array.isArray(data.cities) || data.cities.length > cityCatalog.length) return null;
  const seen = new Set<string>();
  const cities: CitySummary[] = [];
  for (const row of data.cities) {
    const city = byKey.get(row?.key);
    if (!city || seen.has(row.key) || [row.demo_count, row.today_count, row.upcoming_count].some(n => !Number.isSafeInteger(n) || n < 0)) return null;
    seen.add(row.key);
    cities.push({ key: city.key, name: city.name, phrase: city.phrase, demo_count: row.demo_count,
      today_count: row.today_count, upcoming_count: row.upcoming_count });
  }
  return { day: data.day, cities };
}

const directory = ttlCache<CitiesData>(60_000, 4);
const pending = pendingReads<Promise<ApiRead<CitiesData>>>();

/** Today's city directory; `outdated` when the API answered with `no-store` (see ApiRead). */
export async function loadCities(readBase: string): Promise<ApiRead<CitiesData>> {
  const key = `${readBase}\n${helsinkiDay()}`;
  const cached = directory.get(key);
  if (cached) return { data: cached, outdated: false };
  if (pending.has(key)) return pending.get(key)!;
  if (pending.size >= 4) return noRead();
  const since = cacheGeneration();
  const promise: Promise<ApiRead<CitiesData>> = (async (): Promise<ApiRead<CitiesData>> => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1500);
    try {
      const response = await fetch(`${readBase}/cities`, { signal: controller.signal, credentials: 'omit', headers: { Accept: 'application/json' } });
      if (!response.ok) return noRead();
      const result = readCities(await response.json());
      if (!result) return noRead();
      const outdated = sentNoStore(response);
      if (!outdated) directory.set(key, result, since);
      return { data: result, outdated };
    } catch { return noRead(); }
    finally { clearTimeout(timer); }
  })().finally(() => settleRead(pending, key, promise));
  pending.set(key, promise);
  return promise;
}
