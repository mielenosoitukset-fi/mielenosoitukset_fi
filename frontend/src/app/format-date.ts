// One date style per language. English: '29 November 2026' (en-GB) and 24 h time '14:00'.
// Finnish keeps its own formats at each call site; only English goes through here.
type Locale = string | undefined;

/** `29 November 2026` for English; Finnish `29.11.2026`. `at` is a UTC timestamp (date-only values are UTC midnight). */
export function formatDateLocale(locale: Locale, at: number | Date, timeZone: string = 'UTC'): string {
  const date = typeof at === 'number' ? new Date(at) : at;
  if (Number.isNaN(date.getTime())) return '';
  if (locale === 'en') return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone }).format(date);
  return new Intl.DateTimeFormat('fi-FI', { day: 'numeric', month: 'numeric', year: 'numeric', timeZone }).format(date);
}

/** 24 h clock `14:00` (English) in the given zone. */
export function formatClock(date: Date, timeZone: string = 'Europe/Helsinki'): string {
  return new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone }).format(date);
}

/** `YYYY-MM-DD` to the locale's style; anything else is returned unchanged. */
export function formatIsoDate(locale: Locale, value: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  return match ? formatDateLocale(locale, Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]))) : value;
}

/** `29 November 2026, 18:54` in Helsinki time (English). */
export function formatDateTimeEn(date: Date, timeZone: string = 'Europe/Helsinki'): string {
  return `${formatDateLocale('en', date, timeZone)}, ${formatClock(date, timeZone)}`;
}
