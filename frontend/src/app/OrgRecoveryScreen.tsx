import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { SessionSummary } from './session';
import { orgRecoverySubmitPath, orgRequestText } from './org-request-route';
import { useLocale } from './locale';
import { answerMessage } from './server-messages';
import { orgRecoveryBody } from './org-request';
import './information/information.css';
import './contact/contact.css';
import './city-admin/city-admin.css';
import './org-request/org-request.css';

const copy = {
  fi: {
    received: "Kiitos, pyyntö on vastaanotettu. Käsittelemme sen ja ilmoitamme asiasta organisaation tunnetuille osoitteille.",
    checkEmail: "Kiitos! Tarkista sähköpostisi: lähetimme vahvistuslinkin, jos pyynnön voi ottaa käsittelyyn. Avaa linkki 7 päivän kuluessa. Jos viestiä ei kuulu 30 minuutissa, tarkista roskaposti tai ota yhteyttä ylläpitoon yhteydenottolomakkeella.",
    failed: "Pyyntöä ei voitu lähettää. Yritä uudelleen.",
    network: "Pyyntöä ei voitu lähettää. Tarkista yhteys ja yritä uudelleen.",
    how: "Miten pyyntö käsitellään?",
    how1: "Täytä lomake. Kirjautumista ei tarvita.",
    how2: "Emme anna pääsyä pelkän pyynnön perusteella. Varmistamme, että organisaatio on pyynnön takana: organisaatio voi vahvistaa pyynnön julkisesta sähköpostiosoitteestaan tai virallisesta somestaan.",
    how3: "Ilmoitamme pyynnöstä organisaation tunnetuille osoitteille. Organisaation nykyinen hallinnoija voi vastustaa pyyntöä 7 päivän ajan.",
    how4: "Kun pyyntö hyväksytään, uusi hallinnoija saa kutsun sähköpostiinsa. Nykyiset hallinnoijat jäävät ylläpitäjiksi, joten kenenkään pääsyä ei poisteta.",
    request: "Pyyntö",
    nojsBefore: "Lomake vaatii JavaScriptin. Jos se ei ole käytössä, voit ",
    nojsLink: "ottaa yhteyttä",
    nojsAfter: " ja kertoa tilanteesta.",
    need: "Mitä tarvitset?",
    organization: "Organisaatio",
    orgName: "Organisaation nimi",
    links: "Organisaation omat verkkosivut ja some (vapaaehtoinen)",
    linksHint: "Enintään 5 osoitetta, kukin omalle rivilleen. Auttaa meitä varmistamaan, että organisaatio on pyynnön takana.",
    linksPh: "https://esimerkki.fi",
    describe: "Kerro tilanne lyhyesti",
    newManager: "Uusi hallinnoija",
    personToAdd: "Lisättävä henkilö",
    personEmail: "Henkilön sähköpostiosoite",
    personEmailHint: "Kutsu lähetetään tähän osoitteeseen. Henkilöllä pitää olla tili tällä osoitteella tai mahdollisuus luoda se.",
    personRole: "Rooli organisaatiossa",
    member: "Jäsen",
    admin: "Ylläpitäjä",
    yourDetails: "Sinun tietosi",
    yourDetailsHint: "Nämä tiedot näkyvät vain pyynnön käsittelijöille.",
    signedInHint: "Olet kirjautunut sisään. Käytämme tilisi sähköpostiosoitetta.",
    name: "Nimi",
    email: "Sähköpostiosoite",
    emailHint: "Lähetämme tähän osoitteeseen vahvistuslinkin. Linkistä näet myös pyynnön tilan.",
    role: "Roolisi organisaatiossa (vapaaehtoinen)",
    rolePh: "Esim. hallituksen jäsen",
    trap: "Älä täytä tätä kenttää",
    privacyTitle: "Miten käsittelemme tietojasi",
    privacy1: "Tietoja käsittelevät vain pyynnön käsittelijät.",
    privacy2: "Vahvistamaton pyyntö poistetaan 7 päivän kuluttua.",
    privacy3: "Ilmoitamme pyynnöstä organisaation tunnetuille osoitteille.",
    readMore: "Lue lisää ",
    privacyLink: "tietosuojaselosteesta",
    consent: "Hyväksyn, että ylläpito käsittelee pyynnön ja ottaa tarvittaessa yhteyttä organisaatioon.",
    sending: "Lähetetään…",
    submit: "Lähetä pyyntö",
  },
  en: {
    received: "Thank you, the request has been received. We will handle it and notify the known addresses of the organization.",
    checkEmail: "Thank you! Check your email: if the request can be processed, we have sent you a confirmation link. Open the link within 7 days. If the message does not arrive within 30 minutes, check your spam folder or contact the moderators with the contact form.",
    failed: "The request could not be sent. Try again.",
    network: "The request could not be sent. Check your connection and try again.",
    how: "How is the request handled?",
    how1: "Fill in the form. You do not need to sign in.",
    how2: "We do not grant access on the basis of a request alone. We make sure that the organization is behind the request: the organization can confirm the request from its public email address or official social media.",
    how3: "We notify the known addresses of the organization about the request. The current manager of the organization can object to the request for 7 days.",
    how4: "When the request is approved, the new manager gets an invitation by email. The current managers stay on as administrators, so nobody's access is removed.",
    request: "Request",
    nojsBefore: "The form needs JavaScript. If it is not enabled, you can ",
    nojsLink: "contact us",
    nojsAfter: " and describe the situation.",
    need: "What do you need?",
    organization: "Organization",
    orgName: "Name of the organization",
    links: "The organization's own websites and social media (optional)",
    linksHint: "At most 5 addresses, each on its own line. Helps us make sure that the organization is behind the request.",
    linksPh: "https://example.com",
    describe: "Briefly describe the situation",
    newManager: "New manager",
    personToAdd: "Person to add",
    personEmail: "Email address of the person",
    personEmailHint: "The invitation is sent to this address. The person must have an account with this address or be able to create one.",
    personRole: "Role in the organization",
    member: "Member",
    admin: "Administrator",
    yourDetails: "Your details",
    yourDetailsHint: "These details are visible only to the people who handle the request.",
    signedInHint: "You are signed in. We use the email address of your account.",
    name: "Name",
    email: "Email address",
    emailHint: "We send a confirmation link to this address. You can also see the status of the request from the link.",
    role: "Your role in the organization (optional)",
    rolePh: "E.g. board member",
    trap: "Do not fill in this field",
    privacyTitle: "How we process your data",
    privacy1: "Only the people who handle the request process the data.",
    privacy2: "An unconfirmed request is deleted after 7 days.",
    privacy3: "We notify the known addresses of the organization about the request.",
    readMore: "Read more in the ",
    privacyLink: "privacy notice",
    consent: "I accept that the moderators process the request and contact the organization if needed.",
    sending: "Sending…",
    submit: "Send request",
  },
};
type Text = typeof copy.fi;

type Result = { kind: 'success' | 'error'; message: string } | null;

/**
 * Access recovery form (O5). The answer never says whether the organization exists, so the
 * success text is the same for every accepted request. Go stores it; Hallinto decides.
 */
export default function OrgRecoveryScreen({ session }: { session: SessionSummary }) {
  const locale = useLocale();
  const t = copy[locale === 'en' ? 'en' : 'fi'];
  const { recoveryCopy: orgRecoveryCopy, recoveryNeeds: orgRecoveryNeeds } = orgRequestText(locale);
  const [need, setNeed] = useState('lost_access');
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<Result>(null);
  const [startedAt, setStartedAt] = useState(0);
  const [ready, setReady] = useState(false);
  const signedIn = session.authenticated;

  useEffect(() => {
    setReady(true);
    setStartedAt(Date.now());
  }, []);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const body = orgRecoveryBody(new FormData(event.currentTarget), startedAt);
    setSending(true);
    setResult(null);
    try {
      const response = await fetch(orgRecoverySubmitPath, {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify(body),
      });
      const data = await response.json().catch(() => ({}));
      if (response.ok && data.success) {
        setResult({ kind: 'success', message: data.status === 'received'
          ? t.received
          : t.checkEmail });
      } else {
        setResult({ kind: 'error', message: answerMessage(locale, data, t.failed) });
      }
    } catch {
      setResult({ kind: 'error', message: t.network });
    } finally {
      setSending(false);
    }
  };

  return <article className="public-page-shell information-page city-admin-page org-request-page" aria-labelledby="org-recovery-title">
    <header className="public-page-header">
      <div className="public-page-header__content">
        <h1 className="public-page-header__title" id="org-recovery-title">{orgRecoveryCopy.title}</h1>
        <p className="public-page-header__description">{orgRecoveryCopy.description}</p>
      </div>
    </header>
    <div className="public-content-stack">
      <section className="public-prose-card" aria-labelledby="org-recovery-how-title">
        <h2 id="org-recovery-how-title">{t.how}</h2>
        <ol>
          <li>{t.how1}</li>
          <li>{t.how2}</li>
          <li>{t.how3}</li>
          <li>{t.how4}</li>
        </ol>
      </section>

      <section className="public-prose-card" aria-labelledby="org-recovery-form-title">
        <h2 id="org-recovery-form-title">{t.request}</h2>
        {result ? <div className={`flash-message flash-message--inline flash-${result.kind === 'success' ? 'success' : 'error'}`}
          role={result.kind === 'success' ? 'status' : 'alert'}><span className="flash-text">{result.message}</span></div> : null}
        {result?.kind === 'success' ? null
        : !ready ? <p className="city-admin-nojs">{t.nojsBefore}<a href="/contact">{t.nojsLink}</a>{t.nojsAfter}</p>
        : <form className="contact-form city-admin-form" onSubmit={submit}>
          <fieldset className="city-admin-fieldset">
            <legend>{t.need}</legend>
            <div className="org-request-choices">
              {orgRecoveryNeeds.map(item => <label className="org-request-choice" key={item.value}>
                <input type="radio" name="need" value={item.value} checked={need === item.value} onChange={() => setNeed(item.value)} />
                <span><strong>{item.label}</strong><small>{item.hint}</small></span>
              </label>)}
            </div>
          </fieldset>

          <fieldset className="city-admin-fieldset">
            <legend>{t.organization}</legend>
            <label htmlFor="org-recovery-name">{t.orgName}</label>
            <input id="org-recovery-name" name="organization_name" required minLength={2} maxLength={120} autoComplete="organization" />
            <label htmlFor="org-recovery-links">{t.links}</label>
            <p className="city-admin-hint" id="org-recovery-links-hint">{t.linksHint}</p>
            <textarea id="org-recovery-links" name="links" rows={3} aria-describedby="org-recovery-links-hint" placeholder={t.linksPh} />
            <label htmlFor="org-recovery-description">{t.describe}</label>
            <textarea id="org-recovery-description" name="description" rows={4} maxLength={1500} />
          </fieldset>

          {need === 'lost_access' ? null : <fieldset className="city-admin-fieldset">
            <legend>{need === 'owner_change' ? t.newManager : t.personToAdd}</legend>
            <label htmlFor="org-recovery-person-email">{t.personEmail}</label>
            <p className="city-admin-hint" id="org-recovery-person-email-hint">{t.personEmailHint}</p>
            <input id="org-recovery-person-email" name="person_email" type="email" required maxLength={254} aria-describedby="org-recovery-person-email-hint" />
            {need === 'add_member' ? <>
              <label htmlFor="org-recovery-person-role">{t.personRole}</label>
              <select id="org-recovery-person-role" name="person_role" defaultValue="member">
                <option value="member">{t.member}</option>
                <option value="admin">{t.admin}</option>
              </select>
            </> : null}
          </fieldset>}

          <fieldset className="city-admin-fieldset">
            <legend>{t.yourDetails}</legend>
            <p className="city-admin-hint">{t.yourDetailsHint}</p>
            {signedIn ? <p className="city-admin-hint">{t.signedInHint}</p> : null}
            <label htmlFor="org-recovery-applicant">{t.name}</label>
            <input id="org-recovery-applicant" name="applicant_name" required minLength={2} maxLength={120} autoComplete="name" />
            {signedIn ? null : <>
              <label htmlFor="org-recovery-applicant-email">{t.email}</label>
              <p className="city-admin-hint" id="org-recovery-applicant-email-hint">{t.emailHint}</p>
              <input id="org-recovery-applicant-email" name="applicant_email" type="email" required maxLength={254} autoComplete="email"
                aria-describedby="org-recovery-applicant-email-hint" />
            </>}
            <label htmlFor="org-recovery-role">{t.role}</label>
            <input id="org-recovery-role" name="applicant_role" maxLength={120} placeholder={t.rolePh} />
          </fieldset>

          <div className="org-request-trap" aria-hidden="true">
            <label htmlFor="org-recovery-homepage">{t.trap}</label>
            <input id="org-recovery-homepage" name="homepage" tabIndex={-1} autoComplete="off" />
          </div>

          <section className="city-admin-privacy" aria-labelledby="org-recovery-privacy-title">
            <h3 id="org-recovery-privacy-title">{t.privacyTitle}</h3>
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
