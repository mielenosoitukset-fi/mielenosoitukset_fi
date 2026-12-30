import { useEffect, useState } from 'react';
import { orgRequestPath, orgRequestText } from './org-request-route';
import { useLocale } from './locale';
import { readStatus, statusToken } from './org-request';
import type { OrgRequestState } from './org-request';
import './information/information.css';
import './city-admin/city-admin.css';
import './org-request/org-request.css';

const copy = {
  fi: {
    loading: "Haetaan hakemusta…",
    missing: "Hakemusta ei löytynyt. Tarkista, että avasit koko linkin sähköpostista. Vahvistamaton hakemus poistetaan 7 päivän kuluttua.",
    newApplication: "Tee uusi hakemus",
    own: "Organisaation oma hakemus",
    proposal: "Ehdotus organisaatiosta",
    application: "Hakemus",
    management: "Hallinnointi",
    onboarding: "Perehdytys",
    requested: "Pyydetty",
    notRequested: "Ei pyydetty",
    sent: "Lähetetty",
    updated: "Päivitetty",
    personal: "Linkki on henkilökohtainen. Säilytä se, niin voit tarkistaa tilan myöhemmin.",
  },
  en: {
    loading: "Loading the application…",
    missing: "The application was not found. Check that you opened the whole link from the email. An unconfirmed application is deleted after 7 days.",
    newApplication: "Make a new application",
    own: "The organization's own application",
    proposal: "A suggestion about an organization",
    application: "Application",
    management: "Management",
    onboarding: "Onboarding",
    requested: "Requested",
    notRequested: "Not requested",
    sent: "Sent",
    updated: "Updated",
    personal: "The link is personal. Keep it so that you can check the status later.",
  },
};
type Text = typeof copy.fi;

const date = (value: string, locale: string) => new Date(value).toLocaleDateString(locale === 'en' ? 'en-GB' : 'fi-FI');

/** The private status page. Opening it the first time confirms the applicant's address. */
export default function OrgRequestStatusScreen() {
  const locale = useLocale();
  const t = copy[locale === 'en' ? 'en' : 'fi'];
  const { copy: orgRequestCopy, accessLabels: orgRequestAccessLabels, statusHelp: orgRequestStatusHelp, statusLabels: orgRequestStatusLabels } = orgRequestText(locale);
  const [state, setState] = useState<OrgRequestState>({ kind: 'loading' });

  useEffect(() => {
    const token = statusToken(window.location.hash);
    if (!token) { setState({ kind: 'missing' }); return; }
    void readStatus(token, undefined, locale).then(setState);
  }, [locale]);

  return <article className="public-page-shell information-page city-admin-page org-request-page" aria-labelledby="org-request-status-title">
    <header className="public-page-header">
      <div className="public-page-header__content">
        <h1 className="public-page-header__title" id="org-request-status-title">{orgRequestCopy.statusTitle}</h1>
      </div>
    </header>
    <div className="public-content-stack">
      <section className="public-prose-card org-request-status" aria-live="polite">
        {state.kind === 'loading' ? <p>{t.loading}</p>
        : state.kind === 'missing' ? <>
          <p>{t.missing}</p>
          <p><a href={orgRequestPath}>{t.newApplication}</a></p>
        </>
        : state.kind === 'error' ? <div className="flash-message flash-message--inline flash-error" role="alert"><span className="flash-text">{state.message}</span></div>
        : <>
          <h2>{state.request.organization}</h2>
          <p><span className={`city-admin-status city-admin-status--${state.request.status}`}>{orgRequestStatusLabels[state.request.status] ?? state.request.status}</span></p>
          {orgRequestStatusHelp[state.request.status] ? <p>{orgRequestStatusHelp[state.request.status]}</p> : null}
          {state.request.message ? <p>{state.request.message}</p> : null}
          <dl>
            <dt>{t.application}</dt><dd>{state.request.represents ? t.own : t.proposal}</dd>
            {state.request.access ? <><dt>{t.management}</dt><dd>{orgRequestAccessLabels[state.request.access] ?? state.request.access}</dd></> : null}
            <dt>{t.onboarding}</dt><dd>{state.request.onboarding ? t.requested : t.notRequested}</dd>
            <dt>{t.sent}</dt><dd>{date(state.request.created_at, locale)}</dd>
            <dt>{t.updated}</dt><dd>{date(state.request.updated_at, locale)}</dd>
          </dl>
          <p className="city-admin-hint">{t.personal}</p>
        </>}
      </section>
    </div>
  </article>;
}
