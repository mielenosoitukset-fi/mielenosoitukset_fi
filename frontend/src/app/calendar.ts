import { cacheGeneration, noRead, pendingReads, sentNoStore, settleRead, ttlCache, type ApiRead } from './server-cache';
import { findCity, helsinkiDay } from './cities';
import type { Page } from '../components/listings/types';

export type CalendarMonth = { year: number; month: number; city?: string };
/** total sums the day counts (a multi-day demonstration counts on each day it runs); demonstrations counts each one once. */
export type CalendarData = CalendarMonth & { total: number; demonstrations?: number; days: { date: string; count: number }[] };
/** Whether a listed demonstration runs on day (a multi-day one runs from date to end_date). */
export const runsOn = (event: { date?: string; end_date?: string | null }, day: string) =>
  typeof event.date === 'string' && event.date <= day && (event.end_date && event.end_date > event.date ? event.end_date : event.date) >= day;
/** How many demonstrations the period holds, each counted once. */
export const calendarDemonstrations = (data: CalendarData) => data.demonstrations ?? data.total;
export type CalendarBootstrap = CalendarMonth & { data: CalendarData | null; day: number; page: number; events?: Page | null };
export const monthPath = ({ year, month, city }: CalendarMonth) => `${city ? `/city/${city}/calendar` : '/calendar'}/${year}/${month ? `${month}/` : ''}`;
export const calendarPlace = (period: CalendarMonth) => period.city ? findCity(period.city)?.phrase ?? period.city : 'Suomessa';
export const monthName = ({ year, month }: CalendarMonth) => new Intl.DateTimeFormat('fi-FI', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(Date.UTC(year, month - 1, 1)));
export const monthLength = ({ year, month }: CalendarMonth) => new Date(Date.UTC(year, month, 0)).getUTCDate();
export const dateForDay = (month: CalendarMonth, day: number) => `${month.year}-${String(month.month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
export function currentMonth(): CalendarMonth {
  const [year, month] = helsinkiDay().split('-').map(Number);
  return { year, month };
}
export function adjacentMonth(month: CalendarMonth, offset: number): CalendarMonth {
  const date = new Date(Date.UTC(month.year, month.month - 1 + offset, 1));
  return { year: date.getUTCFullYear(), month: date.getUTCMonth() + 1, ...(month.city ? { city: month.city } : {}) };
}
export function readCalendar(value: unknown, month: CalendarMonth): CalendarData | null {
  if (!value || typeof value !== 'object') return null;
  const data = value as CalendarData;
  if (data.year !== month.year || data.month !== month.month || (data.city ?? '') !== (month.city ?? '') || !Number.isSafeInteger(data.total) || data.total < 0 || !Array.isArray(data.days) || data.days.length > (month.month ? 31 : 366)) return null;
  let previous = '';
  let total = 0;
  for (const row of data.days) {
    if (!row || typeof row.date !== 'string' || row.date <= previous || !Number.isSafeInteger(row.count) || row.count < 1) return null;
    const date = new Date(`${row.date}T00:00:00Z`);
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0,10) !== row.date || date.getUTCFullYear() !== month.year || (month.month && date.getUTCMonth()+1 !== month.month)) return null;
    previous = row.date; total += row.count;
  }
  if (data.demonstrations !== undefined && (!Number.isSafeInteger(data.demonstrations) || data.demonstrations < 0 || data.demonstrations > data.total)) return null;
  return total === data.total ? data : null;
}
/** The public listing query for one calendar day's events, exactly as the agenda reads them. */
export function dayEventsQuery(month: CalendarMonth, date: string, page: number, locale: string) {
  const query = new URLSearchParams({ date_start: date, date_end: date, in_past: 'true', lang: locale, page: String(page), per_page: '20' });
  if (month.city) query.set('city', findCity(month.city)?.name ?? month.city);
  return query.toString();
}
export function selectedDay(month: CalendarMonth, data: CalendarData | null, search: string): number {
  const value = new URLSearchParams(search).get('day');
  const day = value && /^\d{1,2}$/.test(value) ? Number(value) : 0;
  if (day >= 1 && day <= monthLength(month)) return day;
  const today = helsinkiDay();
  if (today.slice(0, 7) === dateForDay(month, 1).slice(0, 7)) return Number(today.slice(8));
  return data?.days.length ? Number(data.days[0].date.slice(8)) : 1;
}

const months = ttlCache<CalendarData>(60_000, 64);
const pending = pendingReads<Promise<ApiRead<CalendarData>>>();
/** One calendar period; `outdated` when the API answered with `no-store` (see ApiRead). */
export async function loadCalendar(base: string, month: CalendarMonth): Promise<ApiRead<CalendarData>> {
  const key = `${base}/calendar/${month.year}${month.month ? `/${month.month}` : ''}${month.city ? `?city=${encodeURIComponent(month.city)}` : ''}`;
  const cached = months.get(key);
  if (cached) return { data: cached, outdated: false };
  if (pending.has(key)) return pending.get(key)!;
  if (pending.size >= 8) return noRead();
  const since = cacheGeneration();
  const request: Promise<ApiRead<CalendarData>> = (async (): Promise<ApiRead<CalendarData>> => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1500);
    try {
      const response = await fetch(key, { signal: controller.signal, credentials: 'omit' });
      if (!response.ok) return noRead();
      const data = readCalendar(await response.json(), month);
      if (!data) return noRead();
      const outdated = sentNoStore(response);
      if (!outdated) months.set(key, data, since);
      return { data, outdated };
    } catch { return noRead(); }
    finally { clearTimeout(timer); }
  })().finally(() => settleRead(pending, key, request));
  pending.set(key, request);
  return request;
}
