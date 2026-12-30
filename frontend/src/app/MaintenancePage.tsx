import type { AppLocale } from './config';

/** Also rendered without JavaScript during a public-site security lockdown. */
export function MaintenancePage({ locale = 'fi' }: { locale?: AppLocale }) {
  const en = locale === 'en';
  return <main className="container-main-content">
    <h1>{en ? 'The service is temporarily closed' : 'Palvelu on tilapäisesti suljettu'}</h1>
    <p>{en ? 'The public site is not available right now. Please try again later.' : 'Julkinen sivusto ei ole juuri nyt käytettävissä. Yritä myöhemmin uudelleen.'}</p>
    <p>{en ? 'While you wait, you can read about ' : 'Odotellessa voit tutustua '}<a href="/kampanja/" style={{ color: 'var(--product-primary, #1d4ed8)', textDecoration: 'underline' }}>{en ? 'our campaign' : 'kampanjaamme'}</a>.</p>
    <p><a href="/users/auth/login" style={{ color: 'var(--product-primary, #1d4ed8)', textDecoration: 'underline' }}>{en ? 'Administrator sign-in' : 'Ylläpidon kirjautuminen'}</a></p>
  </main>;
}
