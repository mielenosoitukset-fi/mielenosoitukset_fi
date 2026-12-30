import { statusTitle, statusLead, statusUnavailable, statusCopyEn, uncheckedServicesNote, type ServiceStatus } from './status';
import { formatIsoDate } from './format-date';
import './status.css';

// '30.11.2026 07:00:00 UTC' → '30 November 2026, 07:00 UTC' (English).
const updatedEn = (value: string) => {
  const m = /^(\d{2})\.(\d{2})\.(\d{4}) (\d{2}:\d{2}):\d{2} UTC$/.exec(value);
  return m ? `${formatIsoDate('en', `${m[3]}-${m[2]}-${m[1]}`)}, ${m[4]} UTC` : value;
};

export default function StatusScreen({ status, locale = 'fi' }: { status: ServiceStatus | null; locale?: string }) {
  const en = locale === 'en';
  const copy = statusCopyEn;
  const note = uncheckedServicesNote(status, locale);
  return <article className="public-page-shell service-status" aria-labelledby="status-title">
    <header className="service-status-header">
      <h1 id="status-title">{en ? copy.title : statusTitle}</h1><p>{en ? copy.lead : statusLead}</p>
    </header>
    <p className={`service-status-summary service-status--${status?.overall_ok ? 'ok' : 'err'}`} role="status">
      {status ? (status.overall_ok ? (en ? copy.ok : 'Tarkistetut palvelut toimivat') : (en ? copy.err : 'Jokin tarkistettu palvelu ei vastaa')) : (en ? copy.unavailable : statusUnavailable)}
    </p>
    {status && <>
      <dl className="service-status-list">{status.services.map(service => <div key={service.name}>
        <dt>{en ? copy.names[service.name] ?? service.name : service.name}</dt>
        <dd className={`service-status--${service.status}`}>{en ? copy.messages[service.message] ?? service.message : service.message}</dd>
      </div>)}</dl>
      <p className="service-status-meta">{en ? `${copy.updated}: ${updatedEn(status.updated_at)} · ${copy.latency} ${status.latency_ms} ms` : `Päivitetty: ${status.updated_at} · Viive ${status.latency_ms} ms`}</p>
    </>}
    {note && <p>{note}</p>}
    <a className="detail-button" href="/demonstrations">{en ? copy.all : 'Kaikki mielenosoitukset'}</a>
  </article>;
}
