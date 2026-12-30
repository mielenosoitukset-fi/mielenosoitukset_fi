import { useEffect, useRef, useState } from 'react';
import { cityKey, helsinkiDay, readCities } from '../app/cities';
import type { CitiesData } from '../app/cities';
import { citiesCopy } from '../components/cities/copy';
import { useDayRollover } from '../components/cities/useDayRollover';
import { CityDirectory } from '../components/cities/CityDirectory';
import '../components/cities/cities.css';

function filters() {
  // The server render has no query string; a filtered URL is never hydrated (see client.tsx).
  const query = new URLSearchParams(typeof window === 'undefined' ? '' : window.location.search);
  return { search: (query.get('q') ?? '').slice(0, 200), today: query.get('today') === '1' };
}

export default function CitiesPage({ initialData, endpoint, locale = 'fi' }: { initialData: CitiesData | null; endpoint: string; locale?: string }) {
  const copy = citiesCopy(locale);
  const [data, setData] = useState(initialData);
  const [filter, setFilter] = useState(filters);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(!initialData);
  const request = useRef<AbortController | null>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  useDayRollover(data?.day ?? helsinkiDay());
  useEffect(() => {
    const restore = () => setFilter(filters());
    window.addEventListener('popstate', restore);
    return () => { window.removeEventListener('popstate', restore); request.current?.abort(); };
  }, []);
  function change(next: typeof filter, push = false) {
    setFilter(next);
    const query = new URLSearchParams(window.location.search);
    if (next.search) query.set('q', next.search); else query.delete('q');
    if (next.today) query.set('today', '1'); else query.delete('today');
    const url = `${window.location.pathname}${query.size ? `?${query}` : ''}`;
    window.history[push ? 'pushState' : 'replaceState']({ cityFilter: true }, '', url);
  }
  async function retry() {
    if (request.current) return;
    const controller = new AbortController(); request.current = controller;
    const timer = window.setTimeout(() => controller.abort(), 5000);
    setLoading(true); setFailed(false);
    try {
      const response = await fetch(endpoint, { credentials: 'omit', signal: controller.signal });
      if (!response.ok) throw new Error('Directory unavailable');
      const result = readCities(await response.json());
      if (!result) throw new Error('Invalid directory');
      setData(result);
      searchInput.current?.focus();
    } catch { setFailed(true); }
    finally { clearTimeout(timer); request.current = null; setLoading(false); }
  }
  const available = data?.cities ?? [];
  const rows = available.filter(city => (!filter.today || city.today_count > 0)
    && cityKey(city.name).includes(cityKey(filter.search)));
  const split = !filter.search && !filter.today;
  const active = rows.filter(city => city.demo_count > 0);
  const others = rows.filter(city => city.demo_count === 0);
  const todayCities = available.filter(city => city.today_count > 0).length;
  return <article className="city-discovery">
    <header className="city-intro"><div><h1>{copy.title}</h1>
      <p>{copy.intro}</p></div>
      <a className="detail-button" href="/mielenosoitukset-tanaan">{copy.todayLink} <span aria-hidden="true">→</span></a>
    </header>
    <section className="city-search-panel" aria-label={copy.searchPanel}>
      <form onSubmit={event => event.preventDefault()}>
        <label className="city-search-label" htmlFor="city-search-input">{copy.searchLabel}</label>
        <div className="city-search-row"><input ref={searchInput} id="city-search-input" type="search" placeholder={copy.searchPlaceholder} maxLength={200}
          value={filter.search} onChange={event => change({ ...filter, search: event.target.value })} aria-controls={data ? 'city-directory' : undefined} />
          {filter.search && <button className="detail-button detail-button--quiet" type="button" onClick={() => { change({ ...filter, search: '' }); searchInput.current?.focus(); }}>{copy.clearSearch}</button>}</div>
      </form>
      <div className="city-filter-row" role="group" aria-label={copy.filterGroup}>
        <button className="detail-button" type="button" aria-pressed={!filter.today} onClick={() => change({ ...filter, today: false }, true)}>{copy.allCities}</button>
        <button className="detail-button" type="button" aria-pressed={filter.today} onClick={() => change({ ...filter, today: true }, true)}>{copy.todayEvents}{data ? ` (${todayCities})` : ''}</button>
      </div>
    </section>
    {loading && <p role="status">{copy.loading}</p>}
    {failed && <section className="city-error" role="alert"><p>{copy.failed}</p>
      <button className="detail-button" type="button" disabled={loading} onClick={() => void retry()}>{copy.retry}</button></section>}
    {data && <><p className="city-result-count" role="status" aria-live="polite">{copy.count(rows.length)}</p>
      {split ? <>
        {active.length > 0 && <><h2 className="city-section-title">{copy.activeTitle}</h2>
          <CityDirectory cities={active} loading={loading} idPrefix="city" locale={locale} /></>}
        {others.length > 0 && <><h2 className="city-section-title">{copy.otherTitle}</h2>
          <CityDirectory cities={others} loading={loading} idPrefix="other-city" locale={locale} /></>}
      </> : <CityDirectory cities={rows} loading={loading} showJumpLinks={!filter.search} locale={locale} />}
      {!rows.length && <section className="city-empty"><h2>{filter.today ? copy.emptyToday : copy.emptyNone}</h2>
        <p>{copy.emptyHint}</p><button className="detail-button" type="button" onClick={() => { change({ search: '', today: false }, true); searchInput.current?.focus(); }}>{copy.showAll}</button></section>}
    </>}
  </article>;
}
