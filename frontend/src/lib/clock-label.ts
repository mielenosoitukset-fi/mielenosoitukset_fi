/**
 * `14.00` in Finnish, `14:00` (24 h) in English; empty for anything that is not a clock time.
 *
 * Kept apart from the detail page's content helpers so that event cards on listing pages
 * do not load the description sanitizer with it.
 */
export function clockLabel(value: string | null | undefined, locale: string = 'fi'): string {
  const clock = typeof value === 'string' ? value.trim() : '';
  return /^\d{2}:\d{2}(?::\d{2})?$/.test(clock) ? (locale === 'en' ? clock.slice(0, 5) : clock.slice(0, 5).replace(':', '.')) : '';
}
