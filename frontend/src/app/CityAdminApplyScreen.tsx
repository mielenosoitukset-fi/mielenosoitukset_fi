import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { SessionSummary } from './session';
import { cityCatalog, findCity } from './cities';
import { applyCopy } from './city-admin-apply-copy';
import type { ApplyCopy } from './city-admin-apply-copy';
import type { AppLocale } from './config';
import { answerMessage } from './server-messages';
import {
  cityAdminMinePath, cityAdminPath, cityAdminSubmitPath, nationallyManagedCities,
} from './city-admin-route';
import './information/information.css';
import './contact/contact.css';
import './city-admin/city-admin.css';

type Application = { id: string; city_keys: string[]; status: string; created_at: string };
type Result = { kind: 'success' | 'error'; message: string } | null;

const cityName = (key: string) => findCity(key)?.name ?? key;
const applicableCities = cityCatalog.filter(city => !nationallyManagedCities.has(city.key));

/** Public coverage bands only; the API never sends names or counts. */
export type Coverage = Record<string, 'none' | 'single' | 'team' | 'national'>;

export function readCoverage(value: unknown): Coverage | null {
  const cities = (value as { cities?: unknown } | null)?.cities;
  if (!cities || typeof cities !== 'object') return null;
  const result: Coverage = {};
  for (const [key, band] of Object.entries(cities)) {
    if (band === 'none' || band === 'single' || band === 'team' || band === 'national') result[key] = band;
  }
  return Object.keys(result).length ? result : null;
}

const coverageGroups = (copy: ApplyCopy) => [
  { band: 'none', label: copy.groupNone },
  { band: 'single', label: copy.groupSingle },
  { band: 'team', label: copy.groupTeam },
] as const;

/** Choose cities from the catalog; a datalist keeps 300+ names usable on mobile. */
function CityPicker({ copy, id, label, hint, value, onChange, max, allowNational, coverage }: {
  copy: ApplyCopy; id: string; label: string; hint: string; value: string[]; onChange: (keys: string[]) => void;
  max: number; allowNational: boolean; coverage?: Coverage | null;
}) {
  const [draft, setDraft] = useState('');
  const [problem, setProblem] = useState('');
  const options = allowNational ? cityCatalog : applicableCities;
  const pick = (city: ReturnType<typeof findCity>) => {
    if (!city) { setProblem(copy.pickFromList); return; }
    if (!allowNational && nationallyManagedCities.has(city.key)) {
      setProblem(copy.nationallyManaged(city.name));
      return;
    }
    if (value.length >= max && !value.includes(city.key)) { setProblem(copy.maxCities(max)); return; }
    setProblem('');
    setDraft('');
    if (!value.includes(city.key)) onChange([...value, city.key]);
  };
  const add = () => pick(findCity(draft));
  const grouped = coverage && !allowNational;
  const describedBy = problem ? `${id}-hint ${id}-error` : `${id}-hint`;
  const chipNote = (key: string) => coverage?.[key] === 'none' ? copy.chipNone : coverage?.[key] === 'single' ? copy.chipSingle : '';
  return <div className="city-admin-picker">
    <label htmlFor={id}>{label}</label>
    <p className="city-admin-hint" id={`${id}-hint`}>{hint}</p>
    {grouped ? <select id={id} className="city-admin-picker__select" value="" aria-describedby={describedBy} aria-invalid={problem ? true : undefined}
      onChange={event => pick(findCity(event.target.value))}>
      <option value="">{copy.choose}</option>
      {coverageGroups(copy).map(group => {
        const cities = applicableCities.filter(city => coverage[city.key] === group.band)
          .sort((a, b) => a.name.localeCompare(b.name, copy.sortLocale));
        return cities.length ? <optgroup key={group.band} label={group.label}>
          {cities.map(city => <option key={city.key} value={city.key}>{city.name}</option>)}
        </optgroup> : null;
      })}
    </select> : <>
      <div className="city-admin-picker__row">
        <input id={id} list={`${id}-options`} value={draft} autoComplete="off" aria-describedby={describedBy} aria-invalid={problem ? true : undefined}
          onChange={event => setDraft(event.target.value)}
          onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); add(); } }} />
        <button type="button" className="detail-button detail-button--quiet" onClick={add}>{copy.add}</button>
      </div>
      <datalist id={`${id}-options`}>{options.map(city => <option key={city.key} value={city.name} />)}</datalist>
    </>}
    {problem ? <p className="city-admin-field-error" id={`${id}-error`} role="alert">{problem}</p> : null}
    {value.length ? <ul className="city-admin-chips" aria-label={label}>
      {value.map(key => <li key={key}>
        <span>{cityName(key)}{chipNote(key) ? <small className="city-admin-chip-note"> · {chipNote(key)}</small> : null}</span>
        <button type="button" aria-label={copy.remove(cityName(key))} onClick={() => onChange(value.filter(item => item !== key))}>×</button>
      </li>)}
    </ul> : null}
  </div>;
}

function MyApplications({ copy, applications }: { copy: ApplyCopy; applications: Application[] }) {
  if (!applications.length) return null;
  return <section className="public-prose-card" aria-labelledby="city-admin-mine-title">
    <h2 id="city-admin-mine-title">{copy.mineTitle}</h2>
    <ul className="city-admin-applications">
      {applications.map(item => <li key={item.id}>
        <span>{item.city_keys.map(cityName).join(', ')}</span>
        <span className={`city-admin-status city-admin-status--${item.status}`}>{copy.statuses[item.status] ?? item.status}</span>
        <span className="city-admin-date">{new Date(item.created_at).toLocaleDateString(copy.dateLocale)}</span>
      </li>)}
    </ul>
  </section>;
}

/** The application page. Go stores the application; the national team reviews it as a case. */
export default function CityAdminApplyScreen({ session, apiBase, locale = 'fi' }: { session: SessionSummary; apiBase?: string; locale?: AppLocale }) {
  const copy = applyCopy(locale);
  const [cities, setCities] = useState<string[]>([]);
  const [activeIn, setActiveIn] = useState<string[]>([]);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [applications, setApplications] = useState<Application[]>([]);
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<Result>(null);
  // The form only works with JavaScript, so the server renders a fallback instead of an inert form.
  const [ready, setReady] = useState(false);
  const open = applications.some(item => item.status === 'received' || item.status === 'in_review');

  useEffect(() => {
    setReady(true);
    const preset = findCity(new URLSearchParams(window.location.search).get('city') ?? '');
    if (preset && !nationallyManagedCities.has(preset.key)) setCities([preset.key]);
    if (apiBase) {
      fetch(`${apiBase}/cities/admin-status`, { credentials: 'omit', headers: { Accept: 'application/json' } })
        .then(response => response.ok ? response.json() : null)
        .then(data => setCoverage(readCoverage(data)))
        .catch(() => { /* Without coverage the picker falls back to a plain list. */ });
    }
    if (!session.authenticated) return;
    fetch(cityAdminMinePath, { credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } })
      .then(response => response.ok ? response.json() : null)
      .then(data => { if (data && Array.isArray(data.applications)) setApplications(data.applications); })
      .catch(() => { /* The form works without the status list. */ });
  }, [session.authenticated, apiBase]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (!cities.length) { setResult({ kind: 'error', message: copy.chooseOne }); return; }
    setSending(true);
    setResult(null);
    try {
      const response = await fetch(cityAdminSubmitPath, {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({
          city_keys: cities, about: form.get('about'), references: form.get('references'),
          consent: form.get('consent') === 'on',
          activism: {
            cities: activeIn, organizations: form.get('organizations'),
            experience: form.get('experience'), experience_details: form.get('experience_details'),
          },
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (response.ok && data.success) {
        setApplications([{ id: data.id, city_keys: cities, status: 'received', created_at: new Date().toISOString() }, ...applications]);
        setResult({ kind: 'success', message: copy.received });
      } else {
        setResult({ kind: 'error', message: answerMessage(locale, data, copy.sendFailed) });
      }
    } catch {
      setResult({ kind: 'error', message: copy.sendFailedConnection });
    } finally {
      setSending(false);
    }
  };

  return <article className="public-page-shell information-page city-admin-page" aria-labelledby="city-admin-title">
    <header className="public-page-header">
      <div className="public-page-header__content">
        <h1 className="public-page-header__title" id="city-admin-title">{copy.title}</h1>
        <p className="public-page-header__description">{copy.description}</p>
      </div>
    </header>
    <div className="public-content-stack">
      <section className="public-prose-card" aria-labelledby="city-admin-role-title">
        <h2 id="city-admin-role-title">{copy.roleTitle}</h2>
        <ul>{copy.roleItems.map(item => <li key={item}>{item}</li>)}</ul>
        <p>{copy.roleGoal}</p>
      </section>

      <MyApplications copy={copy} applications={applications} />

      <section className="public-prose-card" aria-labelledby="city-admin-form-title">
        <h2 id="city-admin-form-title">{copy.formTitle}</h2>
        {result ? <div className={`flash-message flash-message--inline flash-${result.kind === 'success' ? 'success' : 'error'}`}
          role={result.kind === 'success' ? 'status' : 'alert'}><span className="flash-text">{result.message}</span></div> : null}
        {result?.kind === 'success' ? null : !session.authenticated ? <p>{copy.accountNeeded}{' '}
          <a href={`/users/auth/login?next=${encodeURIComponent(cityAdminPath)}`}>{copy.signIn}</a> {copy.or}{' '}
          <a href="/users/auth/register">{copy.createAccount}</a>.</p>
        : !ready ? <p className="city-admin-nojs">{copy.noJsLead} <a href="/contact">{copy.noJsLink}</a> {copy.noJsTail}</p>
        : open ? <p>{copy.openApplication}</p>
        : <form className="contact-form city-admin-form" onSubmit={submit} noValidate={false}>
          <CityPicker copy={copy} id="city-admin-cities" label={copy.citiesLabel} hint={coverage ? `${copy.citiesHint} ${copy.coverageHint}` : copy.citiesHintShort}
            value={cities} onChange={setCities} max={5} allowNational={false} coverage={coverage} />
          <label htmlFor="city-admin-about">{copy.aboutLabel}</label>
          <textarea id="city-admin-about" name="about" rows={6} required minLength={50} maxLength={3000} />
          <fieldset className="city-admin-fieldset">
            <legend>{copy.activism}</legend>
            <CityPicker copy={copy} id="city-admin-active" label={copy.activeLabel} hint={copy.activeHint}
              value={activeIn} onChange={setActiveIn} max={10} allowNational />
            <label htmlFor="city-admin-organizations">{copy.organizationsLabel}</label>
            <textarea id="city-admin-organizations" name="organizations" rows={3} maxLength={1000}
              placeholder={copy.organizationsPlaceholder} />
            <label htmlFor="city-admin-experience">{copy.experienceLabel}</label>
            <select id="city-admin-experience" name="experience" required defaultValue="">
              <option value="" disabled>{copy.experienceChoose}</option>
              <option value="none">{copy.experienceNone}</option>
              <option value="some">{copy.experienceSome}</option>
              <option value="lot">{copy.experienceLot}</option>
            </select>
            <label htmlFor="city-admin-experience-details">{copy.experienceDetailsLabel}</label>
            <textarea id="city-admin-experience-details" name="experience_details" rows={3} maxLength={2000} />
          </fieldset>
          <label htmlFor="city-admin-references">{copy.referencesLabel}</label>
          <textarea id="city-admin-references" name="references" rows={3} maxLength={1000}
            placeholder={copy.referencesPlaceholder} />
          <section className="city-admin-privacy" aria-labelledby="city-admin-privacy-title">
            <h3 id="city-admin-privacy-title">{copy.privacyTitle}</h3>
            <ul>{copy.privacyItems.map(item => <li key={item}>{item}</li>)}</ul>
            <p>{copy.privacyLinkLead} <a href="/privacy">{copy.privacyLinkText}</a>.</p>
          </section>
          <label className="city-admin-consent">
            <input type="checkbox" name="consent" required />
            <span>{copy.consentLead} <a href="/privacy">{copy.consentLink}</a>{copy.consentTail === '.' ? '.' : ` ${copy.consentTail}`}</span>
          </label>
          <button type="submit" className="detail-button detail-button--primary" disabled={sending}>
            {sending ? copy.sending : copy.submit}
          </button>
        </form>}
      </section>
    </div>
  </article>;
}
