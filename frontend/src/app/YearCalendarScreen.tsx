import type { CalendarBootstrap } from './calendar';
import { calendarDemonstrations, currentMonth, monthPath } from './calendar';
import { CalendarGrid } from './CalendarGrid';
import { CalendarScope } from './CalendarScope';
import { calendarCopy } from './calendar-copy';
import { findCity, monthLabel, placePhrase } from './cities';
import type { AppLocale } from './config';
import './calendar.css';

export default function YearCalendarScreen({ calendar, locale = 'fi' }: { calendar: CalendarBootstrap; locale?: AppLocale | string }) {
  const { year, data } = calendar;
  const copy = calendarCopy(locale);
  const en = locale === 'en';
  const place = calendar.city ? placePhrase(findCity(calendar.city), calendar.city, locale) : copy.finland;
  return <article className="month-calendar year-calendar">
    <header className="month-calendar-heading"><div><h1>{copy.yearTitle(year)}</h1><p>{en ? `Demonstrations ${place}. Pick a month or a day.` : `Mielenosoitukset ${place}. Valitse kuukausi tai päivä.`}</p></div>
      <a className="calendar-submit" href={monthPath({ ...currentMonth(), city: calendar.city })}>{copy.thisMonth}</a></header>
    <CalendarScope period={calendar} locale={locale} />
    <nav className="month-calendar-nav year-calendar-nav" aria-label={copy.yearNav}>
      {year > 2000 && <a href={monthPath({ ...calendar, year: year-1 })} aria-label={`${copy.previousYear}: ${year-1}`}>← {year-1}</a>}
      <a href={monthPath({ ...calendar, year: currentMonth().year })}>{en ? 'This year' : 'Tämä vuosi'}</a>
      {year < 2100 && <a href={monthPath({ ...calendar, year: year+1 })} aria-label={`${copy.nextYear}: ${year+1}`}>{year+1} →</a>}
    </nav>
    {!data ? <div role="alert" className="calendar-notice"><p>{copy.loadFailed}</p><button type="button" className="detail-button" onClick={() => window.location.reload()}>{copy.retry}</button></div> : <>
      <p className="month-calendar-summary">{en
        ? `${calendarDemonstrations(data)} ${copy.demonstrations(calendarDemonstrations(data))} in ${year}. The number under each day shows how many demonstrations it has.`
        : `${calendarDemonstrations(data)} ${copy.demonstrations(calendarDemonstrations(data))} vuonna ${year}. Päivän numeron alla näkyy mielenosoitusten määrä.`}</p>
      <div className="year-calendar-months">{Array.from({ length:12 }, (_, index) => {
        const period = { ...calendar, month: index+1 };
        const days = data.days.filter(row => Number(row.date.slice(5,7)) === period.month);
        const total = days.reduce((sum,row) => sum+row.count,0);
        return <section className="month-calendar-panel" key={period.month} aria-labelledby={`calendar-month-${period.month}`}>
          <h2 id={`calendar-month-${period.month}`}><a href={monthPath(period)}>{monthLabel(period, locale)}</a></h2>
          <p>{total} {copy.demonstrations(total)}</p>
          <CalendarGrid period={period} days={days} overview locale={locale} />
        </section>;
      })}</div>
    </>}
  </article>;
}
