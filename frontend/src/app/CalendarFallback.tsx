import { adjacentMonth, calendarDemonstrations, dateForDay, monthPath } from './calendar';
import { calendarCopy } from './calendar-copy';
import type { CalendarBootstrap } from './calendar';
import { CalendarScope } from './CalendarScope';
import { dayLabel, findCity, monthLabel, placePhrase } from './cities';
import { todayItems } from './discovery-meta';
import type { AppConfig } from './config';

/** React-owned readable discovery and event links when scripts are unavailable. */
export function CalendarFallback({ calendar, config }: { calendar: CalendarBootstrap; config: AppConfig }) {
  const { data, year, month, day, events, page } = calendar;
  const locale = config.locale;
  const copy = calendarCopy(locale);
  const place = calendar.city ? placePhrase(findCity(calendar.city), calendar.city, locale) : copy.finland;
  const annual = month === 0;
  const previous = annual ? { ...calendar, year: year-1 } : adjacentMonth(calendar,-1);
  const next = annual ? { ...calendar, year: year+1 } : adjacentMonth(calendar,1);
  const eventLinks = todayItems(config, events ?? null);
  return <article className="container-main-content month-calendar">
    <a href="/">Mielenosoitukset.fi</a>
    <h1>{annual ? copy.yearTitle(year) : monthLabel(calendar, locale)}</h1>
    <p>{copy.place(place)}</p>
    <CalendarScope period={calendar} locale={locale} />
    <nav aria-label={annual ? copy.yearNav : copy.monthNav}>
      {previous.year >= 2000 && <a href={monthPath(previous)}>{annual ? copy.previousYear : copy.previousMonth}</a>}{' · '}
      {next.year <= 2100 && <a href={monthPath(next)}>{annual ? copy.nextYear : copy.nextMonth}</a>}
      {!annual && <> · <a href={monthPath({ ...calendar, month:0 })}>{copy.year(year)}</a></>}
    </nav>
    {!data ? <p>{copy.loadFailedRetry}</p> : <>
      <p>{calendarDemonstrations(data)} {copy.demonstrations(calendarDemonstrations(data))}</p>
      {annual ? <ul>{Array.from({ length:12 }, (_, index) => {
        const period = { ...calendar, month:index+1 };
        const total = data.days.filter(row=>Number(row.date.slice(5,7))===period.month).reduce((sum,row)=>sum+row.count,0);
        return <li key={period.month}><a href={monthPath(period)}>{monthLabel(period, locale)}</a>: {total} {copy.demonstrations(total)}</li>;
      })}</ul> : <ul>{data.days.map(row => <li key={row.date}>
        <a href={`${monthPath(calendar)}?day=${Number(row.date.slice(8))}#calendar-agenda`}>{dayLabel(row.date, locale)}: {row.count} {copy.demonstrations(row.count)}</a>
      </li>)}</ul>}
      {!annual && events !== undefined && <section id="calendar-agenda"><h2>{dayLabel(dateForDay(calendar,day), locale)}</h2>
        {events === null ? <p>{copy.eventsFailedReload}</p> : <>
          <ul>{eventLinks.map((event,index) => <li key={event.url}><a href={event.url}>{event.name}</a>{' '}
            {[events.results[index].start_time,events.results[index].city,events.results[index].address].filter(Boolean).join(' · ')}
          </li>)}</ul>
          {events.total === 0 && <p>{copy.noEvents}</p>}
          {page > events.total_pages && <a href={`?day=${day}#calendar-agenda`}>{copy.firstPage}</a>}
          <nav aria-label={copy.pagesNav}>
            {page > 1 && <a href={`?day=${day}&page=${page-1}#calendar-agenda`}>{copy.previousPage}</a>}{' '}
            {page < events.total_pages && <a href={`?day=${day}&page=${page+1}#calendar-agenda`}>{copy.nextPage}</a>}
          </nav>
        </>}
      </section>}
    </>}
    <a href={config.urls.demonstrations}>{copy.allDemonstrations}</a>
  </article>;
}
