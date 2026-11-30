import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { SessionSummary } from './session';
import {
  orgRequestMinePath, orgRequestPath, orgRequestSubmitPath, orgRequestText,
} from './org-request-route';
import type { OrgRequestSummary } from './org-request-route';
import { invitationToken, orgRequestBody, pickedLogo, requestPayload } from './org-request';
import { cityCatalog } from './cities';
import { useLocale } from './locale';
import { answerMessage } from './server-messages';
import './information/information.css';
import './contact/contact.css';
import './city-admin/city-admin.css';
import './org-request/org-request.css';

const cityOptions = (locale: string) => [...cityCatalog].sort((first, second) => first.name.localeCompare(second.name, locale === 'en' ? 'en' : 'fi'));

const copy = {
  fi: {
    mine: "Hakemuksesi",
    suggestion: "ehdotus",
    needLink: "Anna vähintään yksi linkki organisaation verkkosivuille tai someen.",
    received: "Kiitos, hakemus on vastaanotettu. Näet sen tilan tällä sivulla.",
    sentLink: (email: string) => `Kiitos! Lähetimme vahvistuslinkin osoitteeseen ${email}. Avaa linkki 7 päivän kuluessa, niin hakemus siirtyy käsittelyyn. Samasta linkistä näet hakemuksen tilan.`,
    failed: "Hakemusta ei voitu lähettää. Yritä uudelleen.",
    network: "Hakemusta ei voitu lähettää. Tarkista yhteys ja yritä uudelleen.",
    application: "Hakemus",
    who: "Kuka hakee?",
    represent: "Edustan organisaatiota",
    organization: "Organisaatio",
    how: "Miten hakemus käsitellään?",
    how1: "Täytä lomake. Kirjautumista ei tarvita.",
    how2: "Varmistamme, että organisaatio on hakemuksen takana. Organisaatio voi lähettää meille viestin julkisesta sähköpostiosoitteestaan tai virallisesta somestaan, vahvistaa viestimme tai tavata meidät. Pelkkä nimi ei riitä.",
    how3: "Ylläpito käsittelee hakemuksen samoilla periaatteilla kuin mielenosoitusilmoitukset. Emme avaa tiliä esimerkiksi äärioikeistolaisille, syrjiville tai väkivaltaa hyväksyville ryhmille.",
    how4: "Kun hakemus hyväksytään, lähetämme kutsun tilin käyttöön ottamiseen.",
    invited: "Sait kutsun",
    invitedText: "Lähetimme organisaatiolle kutsun hakea tiliä. Kutsu ei avaa tiliä: käsittelemme hakemuksen kuten muutkin, ja varmistamme silloinkin, että organisaatio on hakemuksen takana.",
    nojsBefore: "Lomake vaatii JavaScriptin. Jos se ei ole käytössä, voit ",
    nojsLink: "ottaa yhteyttä",
    nojsAfter: " ja kertoa organisaatiostasi.",
    representHint: "Haen tiliä organisaation puolesta.",
    notRepresent: "En edusta organisaatiota",
    notRepresentHint: "Ehdotan, että otatte yhteyttä organisaatioon. Et saa organisaation oikeuksia.",
    publicIfApproved: "Kun hakemus hyväksytään",
    publicIfAdopted: "Jos organisaatio ottaa tilin käyttöön",
    publicRest: ", nimi, sähköpostiosoite, verkkosivut ja some, logo ja kuvaus näkyvät organisaation julkisella sivulla. Paikkakunta ja Y-tunnus näkyvät vain ylläpidolle.",
    orgName: "Organisaation nimi",
    orgEmail: "Organisaation julkinen sähköpostiosoite",
    optionalParen: "(vapaaehtoinen)",
    orgEmailHint: "Osoitteen pitää näkyä organisaation omilla sivuilla tai somessa.",
    links: "Verkkosivut ja some",
    linksHint: "1–5 osoitetta, kukin omalle rivilleen.",
    linksPh: "https://esimerkki.fi",
    city: "Paikkakunta",
    cityHint: "Valitse, jos kyse on paikallisosastosta tai organisaatio toimii vain yhdellä paikkakunnalla.",
    notSelected: "Ei valittu",
    logo: "Logo",
    logoHint: "PNG- tai JPEG-kuva, enintään 1 Mt.",
    businessId: "Y-tunnus",
    describe: "Kerro lyhyesti organisaation toiminnasta",
    yourDetails: "Sinun tietosi",
    yourDetailsHint: "Nämä tiedot näkyvät vain hakemuksen käsittelijöille, eivät organisaation sivulla.",
    signedInHint: "Olet kirjautunut sisään. Käytämme tilisi sähköpostiosoitetta, ja näet hakemuksen tilan tällä sivulla.",
    name: "Nimi",
    email: "Sähköpostiosoite",
    emailHint: "Lähetämme tähän osoitteeseen vahvistuslinkin. Linkistä näet myös hakemuksen tilan.",
    role: "Roolisi organisaatiossa",
    rolePh: "Esim. hallituksen jäsen",
    manage: "Tilin hallinnointi",
    manageHint: "Kuka hallinnoi organisaatiota palvelussa? Hallinnoija voi kutsua muita organisaation jäseniä omilla tileillään. Valintaa voi muuttaa käsittelyn aikana.",
    accountOrgHint: "Uusi tili organisaation sähköpostiosoitteelle. Pääsy säilyy, vaikka ihmiset vaihtuvat.",
    ownHint: "Sinusta tulee organisaation hallinnoija.",
    needsLogin: "Vaatii kirjautumisen.",
    signIn: "Kirjaudu sisään",
    inviteHint: "Lähetämme kutsun osoitteeseen, jonka organisaatio vahvistaa.",
    inviteEmail: "Osoite, johon kutsu lähetetään",
    onboardingYes: "Haluamme perehdytyksen palvelun käyttöön.",
    onboardingMaybe: "Organisaatio voisi tarvita perehdytyksen palvelun käyttöön.",
    trap: "Älä täytä tätä kenttää",
    privacyTitle: "Miten käsittelemme tietojasi",
    privacy1: "Tietoja käsittelevät vain hakemuksen käsittelijät.",
    privacy2: "Vahvistamaton hakemus poistetaan 7 päivän kuluttua.",
    privacy3: "Hylätyn hakemuksen tiedot poistetaan, kun uudelleenkäsittelyn määräaika on päättynyt.",
    readMore: "Lue lisää ",
    privacyLink: "tietosuojaselosteesta",
    consent: "Hyväksyn, että ylläpito käsittelee hakemuksen ja ottaa tarvittaessa yhteyttä organisaatioon.",
    sending: "Lähetetään…",
    submit: "Lähetä hakemus",
  },
  en: {
    mine: "Your applications",
    suggestion: "suggestion",
    needLink: "Give at least one link to the organization's website or social media.",
    received: "Thank you, the application has been received. You can see its status on this page.",
    sentLink: (email: string) => `Thank you! We sent a confirmation link to ${email}. Open the link within 7 days so that the application can be processed. You can also see the status of the application from the same link.`,
    failed: "The application could not be sent. Try again.",
    network: "The application could not be sent. Check your connection and try again.",
    application: "Application",
    who: "Who is applying?",
    represent: "I represent the organization",
    organization: "Organization",
    how: "How is the application handled?",
    how1: "Fill in the form. You do not need to sign in.",
    how2: "We make sure that the organization is behind the application. The organization can send us a message from its public email address or official social media, confirm our message or meet us. A name alone is not enough.",
    how3: "The moderators handle the application on the same principles as demonstration submissions. We do not open an account for, for example, far-right groups, groups that discriminate or groups that condone violence.",
    how4: "When the application is approved, we send an invitation to start using the account.",
    invited: "You received an invitation",
    invitedText: "We sent the organization an invitation to apply for an account. The invitation does not open an account: we handle the application like any other, and we still make sure that the organization is behind it.",
    nojsBefore: "The form needs JavaScript. If it is not enabled, you can ",
    nojsLink: "contact us",
    nojsAfter: " and tell us about your organization.",
    representHint: "I am applying for an account on behalf of the organization.",
    notRepresent: "I do not represent the organization",
    notRepresentHint: "I suggest that you contact the organization. You will not get the organization's permissions.",
    publicIfApproved: "When the application is approved",
    publicIfAdopted: "If the organization starts using the account",
    publicRest: ", the name, email address, websites and social media, logo and description are shown on the public page of the organization. The city and the business ID are visible only to the moderators.",
    orgName: "Name of the organization",
    orgEmail: "Public email address of the organization",
    optionalParen: "(optional)",
    orgEmailHint: "The address must be visible on the organization's own website or social media.",
    links: "Websites and social media",
    linksHint: "1–5 addresses, each on its own line.",
    linksPh: "https://example.com",
    city: "City",
    cityHint: "Choose if this is a local branch or the organization operates in only one city.",
    notSelected: "Not selected",
    logo: "Logo",
    logoHint: "A PNG or JPEG image, at most 1 MB.",
    businessId: "Business ID",
    describe: "Briefly describe what the organization does",
    yourDetails: "Your details",
    yourDetailsHint: "These details are visible only to the people who handle the application, not on the organization's page.",
    signedInHint: "You are signed in. We use the email address of your account, and you can see the status of the application on this page.",
    name: "Name",
    email: "Email address",
    emailHint: "We send a confirmation link to this address. You can also see the status of the application from the link.",
    role: "Your role in the organization",
    rolePh: "E.g. board member",
    manage: "Managing the account",
    manageHint: "Who manages the organization in the service? The manager can invite other members of the organization with their own accounts. The choice can be changed while the application is being handled.",
    accountOrgHint: "A new account for the email address of the organization. Access stays even when people change.",
    ownHint: "You become the manager of the organization.",
    needsLogin: "Requires signing in.",
    signIn: "Sign in",
    inviteHint: "We send an invitation to an address that the organization confirms.",
    inviteEmail: "Address the invitation is sent to",
    onboardingYes: "We would like an introduction to using the service.",
    onboardingMaybe: "The organization might need an introduction to using the service.",
    trap: "Do not fill in this field",
    privacyTitle: "How we process your data",
    privacy1: "Only the people who handle the application process the data.",
    privacy2: "An unconfirmed application is deleted after 7 days.",
    privacy3: "The data of a rejected application is deleted when the deadline for requesting reconsideration has passed.",
    readMore: "Read more in the ",
    privacyLink: "privacy notice",
    consent: "I accept that the moderators process the application and contact the organization if needed.",
    sending: "Sending…",
    submit: "Send application",
  },
};
type Text = typeof copy.fi;

type Result = { kind: 'success' | 'error'; message: string } | null;

function MyRequests({ requests, t, locale }: { requests: OrgRequestSummary[]; t: Text; locale: string }) {
  const { statusLabels } = orgRequestText(locale === 'en' ? 'en' : 'fi');
  if (!requests.length) return null;
  return <section className="public-prose-card" aria-labelledby="org-request-mine-title">
    <h2 id="org-request-mine-title">{t.mine}</h2>
    <ul className="city-admin-applications">
      {requests.map(item => <li key={item.id}>
        <span>{item.organization}{item.represents ? '' : ` (${t.suggestion})`}</span>
        <span className={`city-admin-status city-admin-status--${item.status}`}>{statusLabels[item.status] ?? item.status}</span>
        <span className="city-admin-date">{new Date(item.created_at).toLocaleDateString(locale === 'en' ? 'en-GB' : 'fi-FI')}</span>
      </li>)}
    </ul>
  </section>;
}

/** The public request form. Go stores the request; Hallinto handles it as a case. */
export default function OrgRequestScreen({ session }: { session: SessionSummary }) {
  const locale = useLocale();
  const en = locale === 'en';
  const t = copy[en ? 'en' : 'fi'];
  const { copy: orgRequestCopy, accessLabels: orgRequestAccessLabels } = orgRequestText(locale);
  const [requests, setRequests] = useState<OrgRequestSummary[]>([]);
  const [represents, setRepresents] = useState(true);
  const [access, setAccess] = useState('organization_account');
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<Result>(null);
  const [startedAt, setStartedAt] = useState(0);
  const [invitation, setInvitation] = useState('');
  // The form only works with JavaScript, so the server renders a fallback instead of an inert form.
  const [ready, setReady] = useState(false);
  const signedIn = session.authenticated;

  useEffect(() => {
    setReady(true);
    setStartedAt(Date.now());
    setInvitation(invitationToken(window.location.search));
    if (!signedIn) return;
    fetch(orgRequestMinePath, { credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } })
      .then(response => response.ok ? response.json() : null)
      .then(data => { if (data && Array.isArray(data.requests)) setRequests(data.requests); })
      .catch(() => { /* The form works without the list. */ });
  }, [signedIn]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = orgRequestBody(form, startedAt, invitation);
    if (!body.links.length) { setResult({ kind: 'error', message: t.needLink }); return; }
    const logo = pickedLogo(form, locale);
    if (logo.problem) { setResult({ kind: 'error', message: logo.problem }); return; }
    const payload = requestPayload(body, logo.file);
    setSending(true);
    setResult(null);
    try {
      const response = await fetch(orgRequestSubmitPath, {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: payload.headers,
        body: payload.body,
      });
      const data = await response.json().catch(() => ({}));
      if (response.ok && data.success) {
        if (data.status === 'received' && data.id) {
          const now = new Date().toISOString();
          setRequests([{ id: data.id, organization: body.organization_name, represents: body.represents, onboarding: body.onboarding,
            access: body.access || undefined, status: 'received', created_at: now, updated_at: now }, ...requests]);
          setResult({ kind: 'success', message: t.received });
        } else {
          setResult({ kind: 'success', message: t.sentLink(body.applicant_email) });
        }
      } else {
        setResult({ kind: 'error', message: answerMessage(locale, data, t.failed) });
      }
    } catch {
      setResult({ kind: 'error', message: t.network });
    } finally {
      setSending(false);
    }
  };

  const loginHref = `/users/auth/login?next=${encodeURIComponent(orgRequestPath)}`;
  return <article className="public-page-shell information-page city-admin-page org-request-page" aria-labelledby="org-request-title">
    <header className="public-page-header">
      <div className="public-page-header__content">
        <h1 className="public-page-header__title" id="org-request-title">{orgRequestCopy.title}</h1>
        <p className="public-page-header__description">{orgRequestCopy.description}</p>
      </div>
    </header>
    <div className="public-content-stack">
      <section className="public-prose-card" aria-labelledby="org-request-how-title">
        <h2 id="org-request-how-title">{t.how}</h2>
        <ol>
          <li>{t.how1}</li>
          <li>{t.how2}</li>
          <li>{t.how3}</li>
          <li>{t.how4}</li>
        </ol>
      </section>

      {invitation ? <section className="public-prose-card" aria-labelledby="org-request-invited-title">
        <h2 id="org-request-invited-title">{t.invited}</h2>
        <p>{t.invitedText}</p>
      </section> : null}

      <MyRequests requests={requests} t={t} locale={locale} />

      <section className="public-prose-card" aria-labelledby="org-request-form-title">
        <h2 id="org-request-form-title">{t.application}</h2>
        {result ? <div className={`flash-message flash-message--inline flash-${result.kind === 'success' ? 'success' : 'error'}`}
          role={result.kind === 'success' ? 'status' : 'alert'}><span className="flash-text">{result.message}</span></div> : null}
        {result?.kind === 'success' ? null
        : !ready ? <p className="city-admin-nojs">{t.nojsBefore}<a href="/contact">{t.nojsLink}</a>{t.nojsAfter}</p>
        : <form className="contact-form city-admin-form" onSubmit={submit}>
          <fieldset className="city-admin-fieldset">
            <legend>{t.who}</legend>
            <div className="org-request-choices">
              <label className="org-request-choice">
                <input type="radio" name="represents" value="yes" checked={represents} onChange={() => setRepresents(true)} />
                <span><strong>{t.represent}</strong><small>{t.representHint}</small></span>
              </label>
              <label className="org-request-choice">
                <input type="radio" name="represents" value="no" checked={!represents} onChange={() => setRepresents(false)} />
                <span><strong>{t.notRepresent}</strong><small>{t.notRepresentHint}</small></span>
              </label>
            </div>
          </fieldset>

          <fieldset className="city-admin-fieldset">
            <legend>{t.organization}</legend>
            <p className="city-admin-hint">{represents ? t.publicIfApproved : t.publicIfAdopted}{t.publicRest}</p>
            <label htmlFor="org-request-name">{t.orgName}</label>
            <input id="org-request-name" name="organization_name" required minLength={2} maxLength={120} autoComplete="organization" />
            <label htmlFor="org-request-email">{t.orgEmail}{represents ? '' : ` ${t.optionalParen}`}</label>
            <p className="city-admin-hint" id="org-request-email-hint">{t.orgEmailHint}</p>
            <input id="org-request-email" name="organization_email" type="email" required={represents} maxLength={254} aria-describedby="org-request-email-hint" />
            <label htmlFor="org-request-links">{t.links}</label>
            <p className="city-admin-hint" id="org-request-links-hint">{t.linksHint}</p>
            <textarea id="org-request-links" name="links" rows={3} required aria-describedby="org-request-links-hint"
              placeholder={t.linksPh} />
            <label htmlFor="org-request-city">{t.city} {t.optionalParen}</label>
            <p className="city-admin-hint" id="org-request-city-hint">{t.cityHint}</p>
            <select id="org-request-city" name="city" defaultValue="" aria-describedby="org-request-city-hint">
              <option value="">{t.notSelected}</option>
              {cityOptions(locale).map(city => <option key={city.key} value={city.key}>{city.name}</option>)}
            </select>
            <label htmlFor="org-request-logo">{t.logo} {t.optionalParen}</label>
            <p className="city-admin-hint" id="org-request-logo-hint">{t.logoHint}</p>
            <input id="org-request-logo" name="logo" type="file" accept="image/png,image/jpeg" aria-describedby="org-request-logo-hint" />
            <label htmlFor="org-request-business-id">{t.businessId} {t.optionalParen}</label>
            <input id="org-request-business-id" name="business_id" inputMode="numeric" pattern="[0-9]{7}-[0-9]" placeholder="1234567-8" />
            <label htmlFor="org-request-description">{t.describe}</label>
            <textarea id="org-request-description" name="description" rows={4} maxLength={1500} />
          </fieldset>

          <fieldset className="city-admin-fieldset">
            <legend>{t.yourDetails}</legend>
            <p className="city-admin-hint">{t.yourDetailsHint}</p>
            {signedIn ? <p className="city-admin-hint">{t.signedInHint}</p> : null}
            <label htmlFor="org-request-applicant">{t.name}</label>
            <input id="org-request-applicant" name="applicant_name" required minLength={2} maxLength={120} autoComplete="name" />
            {signedIn ? null : <>
              <label htmlFor="org-request-applicant-email">{t.email}</label>
              <p className="city-admin-hint" id="org-request-applicant-email-hint">{t.emailHint}</p>
              <input id="org-request-applicant-email" name="applicant_email" type="email" required maxLength={254} autoComplete="email"
                aria-describedby="org-request-applicant-email-hint" />
            </>}
            {represents ? <>
              <label htmlFor="org-request-role">{t.role} {t.optionalParen}</label>
              <input id="org-request-role" name="applicant_role" maxLength={120} placeholder={t.rolePh} />
            </> : null}
          </fieldset>

          {represents ? <fieldset className="city-admin-fieldset">
            <legend>{t.manage}</legend>
            <p className="city-admin-hint">{t.manageHint}</p>
            <div className="org-request-choices">
              <label className="org-request-choice">
                <input type="radio" name="access" value="organization_account" checked={access === 'organization_account'} onChange={() => setAccess('organization_account')} />
                <span><strong>{orgRequestAccessLabels.organization_account}</strong><small>{t.accountOrgHint}</small></span>
              </label>
              <label className={`org-request-choice${signedIn ? '' : ' org-request-choice--disabled'}`}>
                <input type="radio" name="access" value="own_account" disabled={!signedIn} checked={access === 'own_account'} onChange={() => setAccess('own_account')} />
                <span><strong>{orgRequestAccessLabels.own_account}</strong><small>{signedIn ? t.ownHint : <>{t.needsLogin} <a href={loginHref}>{t.signIn}</a>.</>}</small></span>
              </label>
              <label className="org-request-choice">
                <input type="radio" name="access" value="invite" checked={access === 'invite'} onChange={() => setAccess('invite')} />
                <span><strong>{orgRequestAccessLabels.invite}</strong><small>{t.inviteHint}</small></span>
              </label>
            </div>
            {access === 'invite' ? <>
              <label htmlFor="org-request-invite-email">{t.inviteEmail}</label>
              <input id="org-request-invite-email" name="invite_email" type="email" required maxLength={254} />
            </> : null}
          </fieldset> : null}

          <label className="city-admin-consent">
            <input type="checkbox" name="onboarding" />
            <span>{represents ? t.onboardingYes : t.onboardingMaybe}</span>
          </label>

          <div className="org-request-trap" aria-hidden="true">
            <label htmlFor="org-request-homepage">{t.trap}</label>
            <input id="org-request-homepage" name="homepage" tabIndex={-1} autoComplete="off" />
          </div>

          <section className="city-admin-privacy" aria-labelledby="org-request-privacy-title">
            <h3 id="org-request-privacy-title">{t.privacyTitle}</h3>
            <ul>
              <li>{t.privacy1}</li>
              <li>{t.privacy2}</li>
              <li>{t.privacy3}</li>
            </ul>
            <p>{t.readMore}<a href="/privacy">{t.privacyLink}</a>.</p>
          </section>
          <label className="city-admin-consent">
            <input type="checkbox" name="consent" required />
            <span>{t.consent}</span>
          </label>
          <button type="submit" className="detail-button detail-button--primary" disabled={sending}>
            {sending ? t.sending : t.submit}
          </button>
        </form>}
      </section>
    </div>
  </article>;
}
