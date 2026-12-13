import { useEffect, useState } from 'react';
import { adjacentMonth, calendarDemonstrations, runsOn, currentMonth, dateForDay, dayEventsQuery, monthPath } from './calendar';
import { calendarCopy } from './calendar-copy';
import type { CalendarBootstrap } from './calendar';
import type { AppConfig } from './config';
import type { SessionSummary } from './session';
import { dayLabel, findCity, helsinkiDay, monthLabel, placePhrase } from './cities';
import { CalendarGrid } from './CalendarGrid';
import { CalendarScope } from './CalendarScope';
import { listingProps, validListingPage } from './listing';
import type { Page } from '../components/listings/types';
import { DemonstrationCards } from '../components/listings/DemonstrationCard';
import '../components/listings/react-listing.css';
import './calendar.css';

export default function CalendarScreen({ calendar, config, session }: {
  calendar: CalendarBootstrap; config: AppConfig; session: SessionSummary;
}) {
  const { data, day, page } = calendar;
  const locale = config.locale;
  const copy = calendarCopy(locale);
  const place = calendar.city ? placePhrase(findCity(calendar.city), calendar.city, locale) : copy.finland;
  const date = dateForDay(calendar, day);
  const count = calendar.events?.total ?? data?.days.find(row => row.date === date)?.count ?? 0;
  const [events, setEvents] = useState<Page | null>(calendar.events ?? null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const props = listingProps({ name: 'listing', scope: 'all' }, config, session);
  useEffect(() => {
    if (window.location.hash !== '#calendar-agenda') return;
    const land = () => {
      document.getElementById('calendar-agenda')?.scrollIntoView({ block: 'start' });
      document.getElementById('calendar-day')?.focus({ preventScroll: true });
    };
    // A server-rendered month can hydrate before the asynchronously loaded style.css
    // applies, and that stylesheet makes <body> the scroll container: a scroll made
    // before it is lost, and it also cancels the browser's own fragment scroll. The
    // load event waits for those stylesheets.
    if (document.readyState === 'complete') { land(); return; }
    window.addEventListener('load', land, { once: true });
    return () => window.removeEventListener('load', land);
  }, [date, page]);
  useEffect(() => {
    if (calendar.events && attempt === 0) { setEvents(calendar.events); setFailed(false); return; }
    setEvents(null); setFailed(false);
    if (!data || count === 0) return;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10_000);
    const query = dayEventsQuery(calendar, date, page, config.locale);
    void fetch(`${config.apiBase}/demonstrations?${query}`, { signal: controller.signal, credentials: 'omit' })
      .then(async response => {
        if (!response.ok) throw new Error('Calendar day unavailable');
        const result: unknown = await response.json();
        if (!validListingPage(result) || result.results.some(event => !runsOn(event, date))) throw new Error('Invalid calendar day');
        if (!controller.signal.aborted) setEvents(result);
      }).catch(() => { if (!disposed) setFailed(true); })
      .finally(() => clearTimeout(timer));
    let disposed = false;
    return () => { disposed = true; clearTimeout(timer); controller.abort(); };
  }, [date, page, count, data, config.apiBase, config.locale, attempt, calendar.events, calendar.city]);
  const previous = adjacentMonth(calendar, -1);
  const next = adjacentMonth(calendar, 1);
  const href = (selected: number, page = 1) => `${monthPath(calendar)}?day=${selected}${page > 1 ? `&page=${page}` : ''}#calendar-agenda`;
  return <article className="month-calendar">
    <header className="month-calendar-heading"><div><h1>{copy.title}</h1><p>{copy.intro(place)}</p></div>
      <a className="calendar-submit" href={config.urls.submit}>{copy.submit}</a></header>
    <CalendarScope period={calendar} locale={locale} />
    <section className="month-calendar-panel" aria-labelledby="calendar-month">
      <div className="month-calendar-nav"><h2 id="calendar-month">{monthLabel(calendar, locale)}</h2>
        <nav aria-label={copy.monthNav}>
          {previous.year >= 2000 && <a href={monthPath(previous)} aria-label={copy.previousMonthLabel(monthLabel(previous, locale))}>{copy.previous}</a>}
          <a href={monthPath({ ...currentMonth(), city: calendar.city })}>{copy.thisMonth}</a>
          {next.year <= 2100 && <a href={monthPath(next)} aria-label={copy.nextMonthLabel(monthLabel(next, locale))}>{copy.next}</a>}
        </nav></div>
      {!data ? <div role="alert" className="calendar-notice"><p>{copy.loadFailed}</p><button type="button" className="detail-button" onClick={() => window.location.reload()}>{copy.retry}</button></div> : <>
        <p className="month-calendar-summary">{copy.monthSummary(calendarDemonstrations(data), copy.demonstrations(calendarDemonstrations(data)))}</p>
        <CalendarGrid period={calendar} days={data.days} selected={day} locale={locale} />
        <div className="month-calendar-links"><span suppressHydrationWarning>{copy.today(dayLabel(helsinkiDay(), locale))}</span><a href={monthPath({ ...calendar, month: 0 })}>{copy.year(calendar.year)}</a></div>
      </>}
    </section>
    {data && <section className="calendar-agenda public-demonstration-list" id="calendar-agenda" aria-labelledby="calendar-day">
      <h2 id="calendar-day" tabIndex={-1}>{dayLabel(date, locale)}</h2>
      {count === 0 ? <div className="calendar-notice"><p>{copy.noEvents}</p><a href={config.urls.demonstrations}>{copy.seeUpcoming}</a></div>
        : failed ? <div role="alert" className="calendar-notice"><p>{copy.eventsFailed}</p><button type="button" className="detail-button" onClick={() => setAttempt(value => value + 1)}>{copy.retry}</button></div>
        : !events ? <p role="status">{copy.loadingEvents}</p>
        : events.page > events.total_pages ? <div className="calendar-notice"><p>{copy.emptyPage}</p><a href={href(day)}>{copy.firstPage}</a></div>
        : <><p role="status">{events.total === 0 ? copy.changed : copy.showing(events.result_start, events.result_end, events.total)}</p>
          <div className="demos-grid"><DemonstrationCards events={events.results} props={props} /></div>
          {(events.total_pages > 1) && <nav className="calendar-pagination" aria-label={copy.pagesNav}>
            {page > 1 && <a href={href(day, page - 1)}>← {copy.previousPage}</a>}
            <span>{copy.pageOf(events.page, events.total_pages)}</span>
            {page < events.total_pages && <a href={href(day, page + 1)}>{copy.nextPage} →</a>}
          </nav>}</>}
    </section>}
  </article>;
}
