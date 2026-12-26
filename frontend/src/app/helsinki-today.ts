/** Today's date in Helsinki as `YYYY-MM-DD`. Its own module so that the fundraising bar does not pull the whole fundraising parser into every page. */
export function helsinkiToday(now = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki', year: 'numeric', month: '2-digit', day: '2-digit' }).format(now);
}
