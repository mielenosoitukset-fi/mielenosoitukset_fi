import { Fragment } from 'react';
import { groupCities } from '../../app/cities';
import type { CitySummary } from '../../app/cities';
import { citiesCopy } from './copy';

export function CityDirectory({ cities, loading = false, showJumpLinks = true, idPrefix = 'city', locale = 'fi' }: { cities: CitySummary[]; loading?: boolean; showJumpLinks?: boolean; idPrefix?: string; locale?: string }) {
  const copy = citiesCopy(locale);
  const groups = groupCities(cities);
  return <div className="city-directory" id={idPrefix === 'city' ? 'city-directory' : `${idPrefix}-directory`} aria-busy={loading}>
    {showJumpLinks && groups.length > 0 && <nav className="city-letter-links" aria-label={copy.nav}>
      {groups.map(group => <Fragment key={group.letter}><a href={`#${idPrefix}-letter-${group.letter}`}>{group.letter}</a>{' '}</Fragment>)}
    </nav>}
    {groups.map(group => <section className="city-letter-group" key={group.letter} aria-labelledby={`${idPrefix}-letter-${group.letter}`}>
      <h2 id={`${idPrefix}-letter-${group.letter}`}>{group.letter}</h2>
      <ul>{group.cities.map(city => <li key={city.key} data-city-key={city.key}>
        <a className="city-main-link" href={`/city/${city.key}`}><span className="city-name">{city.name}</span>
          {city.upcoming_count > 0 && <>{' '}<span className="city-upcoming" aria-hidden="true">({city.upcoming_count})</span>
            <span className="city-link-context visually-hidden"> {copy.upcoming(city.upcoming_count)}</span></>}</a>{' '}
        {city.today_count > 0 && <a className="city-today-count" href={`/city/${city.key}/tanaan`}>{copy.today(city.today_count)}<span className="city-link-context visually-hidden">: {city.name}</span></a>}
      </li>)}</ul>
    </section>)}
  </div>;
}
