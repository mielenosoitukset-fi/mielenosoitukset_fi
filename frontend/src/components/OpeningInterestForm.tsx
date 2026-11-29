import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { emailLooksValid, openingCopyFor, submitOpeningInterest } from '../app/opening-interest';
import { useLocale } from '../app/locale';
import type { OpeningInterest } from '../app/opening-interest';

type Choice<T extends string> = { value: T; label: string };
const willing: Choice<'yes' | 'maybe' | 'no'>[] = [{ value: 'yes', label: 'Kyllä' }, { value: 'maybe', label: 'Ehkä' }, { value: 'no', label: 'En' }];
const bands: Choice<'under10' | '10to20' | 'over20'>[] = [
  { value: 'under10', label: 'alle 10 euroa' }, { value: '10to20', label: '10–20 euroa' }, { value: 'over20', label: 'yli 20 euroa' }];
const willingEn: Choice<'yes' | 'maybe' | 'no'>[] = [{ value: 'yes', label: 'Yes' }, { value: 'maybe', label: 'Maybe' }, { value: 'no', label: 'No' }];
const bandsEn: Choice<'under10' | '10to20' | 'over20'>[] = [
  { value: 'under10', label: 'under 10 euros' }, { value: '10to20', label: '10–20 euros' }, { value: 'over20', label: 'over 20 euros' }];

const copy = {
  fi: {
    thanks: 'Kiitos, vahvista sähköpostisi', sentBefore: 'Lähetimme viestin osoitteeseen ', sentAfter: '. Avaa viestistä vahvistuslinkki, niin ilmoittautumisesi tulee voimaan.',
    notArrived: 'Eikö viesti tullut? Tarkista roskaposti. Voit perua ilmoittautumisen milloin tahansa viestin linkistä.',
    title: 'Ilmoittaudu kiinnostuneeksi', noCommitment: 'Ei sitoumusta. Kerromme paikan, kun se varmistuu.',
    trap: 'Älä täytä tätä kenttää', email: 'Sähköposti', emailPh: 'nimi@esimerkki.fi', city: 'Paikkakunta', optional: '(valinnainen)', cityPh: 'Esimerkiksi Tampere',
    more: 'Kerro halutessasi lisää', payQ: 'Olisitko valmis maksamaan pääsylipusta? ', howMuch: 'Kuinka paljon? ',
    qnote: 'Nyt ei makseta mitään eikä luvata mitään. Vastaus auttaa meitä valitsemaan sopivan paikan. Paikka ja hinta tarkentuvat myöhemmin.',
    consent: 'Sallin sähköpostiosoitteeni, paikkakuntani ja vapaaehtoiset vastaukseni käytön avajaisia koskeviin viesteihin. Vahvistan ilmoittautumisen sähköpostitse ja voin perua sen milloin tahansa yhdellä klikkauksella. Tiedot poistetaan avajaisten jälkeen, ellen anna uutta suostumusta. ',
    privacy: 'Tietosuojaseloste', sending: 'Lähetetään…',
  },
  en: {
    thanks: 'Thank you, confirm your email', sentBefore: 'We sent a message to ', sentAfter: '. Open the confirmation link in the message and your sign-up takes effect.',
    notArrived: 'Did the message not arrive? Check your spam folder. You can withdraw your sign-up at any time with the link in the message.',
    title: 'Register your interest', noCommitment: 'No commitment. We will tell you the venue when it is confirmed.',
    trap: 'Do not fill in this field', email: 'Email', emailPh: 'name@example.com', city: 'City', optional: '(optional)', cityPh: 'For example Tampere',
    more: 'Tell us more if you like', payQ: 'Would you be willing to pay for a ticket? ', howMuch: 'How much? ',
    qnote: 'Nothing is paid or promised now. Your answer helps us choose a suitable venue. The venue and the price will be confirmed later.',
    consent: 'I allow my email address, my city and my voluntary answers to be used for messages about the opening event. I confirm the sign-up by email and can withdraw it at any time with a single click. The data is deleted after the opening event unless I give new consent. ',
    privacy: 'Privacy notice', sending: 'Sending…',
  },
};

function Radios<T extends string>({ name, choices, value, onChange }: { name: string; choices: Choice<T>[]; value: string; onChange: (value: T) => void }) {
  return <div className="kx-radios">{choices.map(choice => <label key={choice.value} className="kx-radio">
    <input type="radio" name={name} value={choice.value} checked={value === choice.value} onChange={() => onChange(choice.value)} />
    <span>{choice.label}</span>
  </label>)}</div>;
}

export function OpeningInterestForm({ privacyUrl }: { privacyUrl: string }) {
  const locale = useLocale();
  const en = locale === 'en';
  const t = copy[en ? 'en' : 'fi'];
  const openingCopy = openingCopyFor(locale);
  const [email, setEmail] = useState('');
  const [city, setCity] = useState('');
  const [consent, setConsent] = useState(false);
  const [pay, setPay] = useState<OpeningInterest['willingToPay']>('');
  const [band, setBand] = useState<OpeningInterest['priceBand']>('');
  const [errors, setErrors] = useState<{ email?: string; consent?: string }>({});
  const [banner, setBanner] = useState('');
  const [pending, setPending] = useState(false);
  const [sentTo, setSentTo] = useState('');
  const [trap, setTrap] = useState('');
  const bannerRef = useRef<HTMLParagraphElement>(null);
  // A failed send moves focus to the message, so keyboard and screen reader users hear it.
  useEffect(() => { if (banner) bannerRef.current?.focus(); }, [banner]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const next = {
      ...(emailLooksValid(email) ? {} : { email: openingCopy.invalidEmail }),
      ...(consent ? {} : { consent: openingCopy.consentRequired }),
    };
    setErrors(next);
    setBanner('');
    if (next.email || next.consent) return;
    setPending(true);
    // The ticket questions are optional and only sent when answered; the band needs a "yes" or "maybe".
    const answered = pay === 'yes' || pay === 'maybe';
    const result = await submitOpeningInterest({
      email: email.trim(), city: city.trim(), consent, willingToPay: pay, priceBand: answered ? band : '', website: trap }, locale);
    setPending(false);
    if (result.ok) setSentTo(email.trim());
    else setBanner(result.message);
  }

  if (sentTo) return <div className="kv-form" role="status">
    <span className="kv-ok"><i className="fa-solid fa-check" aria-hidden="true" /></span>
    <h3>{t.thanks}</h3>
    <p className="kv-done-text">{t.sentBefore}<b>{sentTo}</b>{t.sentAfter}</p>
    <p className="kv-small kv-done-text">{t.notArrived}</p>
  </div>;

  return <form className="kv-form" onSubmit={submit} noValidate aria-busy={pending || undefined}>
    <h3>{t.title}</h3>
    <p className="kv-small">{t.noCommitment}</p>
    {banner && <p ref={bannerRef} tabIndex={-1} className="kv-banner kv-banner--err" role="alert"><i className="fa-solid fa-circle-exclamation" aria-hidden="true" /><span>{banner}</span></p>}
    <fieldset className="kv-bare" disabled={pending}>
      <div className="kv-trap" aria-hidden="true"><label>{t.trap}<input name="website" tabIndex={-1} autoComplete="off" value={trap} onChange={event => setTrap(event.target.value)} /></label></div>
      <div className="form-group">
        <label className="form-label" htmlFor="ie">{t.email} <span className="kv-req">*</span></label>
        <input id="ie" name="email" className="form-control" type="email" autoComplete="email" placeholder={t.emailPh}
          value={email} onChange={event => setEmail(event.target.value)} aria-invalid={errors.email ? true : undefined} aria-describedby={errors.email ? 'ie-err' : undefined} />
        {errors.email && <p id="ie-err" className="kv-err" role="alert"><i className="fa-solid fa-circle-exclamation" aria-hidden="true" /> {errors.email}</p>}
      </div>
      <div className="form-group">
        <label className="form-label" htmlFor="ic">{t.city} <span className="kv-opt">{t.optional}</span></label>
        <input id="ic" name="city" className="form-control" autoComplete="address-level2" placeholder={t.cityPh} value={city} onChange={event => setCity(event.target.value)} />
      </div>
      <details className="kv-more">
        <summary>{t.more}</summary>
        <div>
          <fieldset className="kv-q"><legend>{t.payQ}<span className="kv-opt">{t.optional}</span></legend>
            <Radios name="willing" choices={en ? willingEn : willing} value={pay} onChange={setPay} /></fieldset>
          {(pay === 'yes' || pay === 'maybe') && <fieldset className="kv-q"><legend>{t.howMuch}<span className="kv-opt">{t.optional}</span></legend>
            <Radios name="band" choices={en ? bandsEn : bands} value={band} onChange={setBand} /></fieldset>}
          <p className="kv-small kv-qnote">{t.qnote}</p>
        </div>
      </details>
      <label className="kv-consent">
        <input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} aria-invalid={errors.consent ? true : undefined} />
        <span>{t.consent}<a href={privacyUrl}>{t.privacy}</a></span>
      </label>
      {errors.consent && <p className="kv-err" role="alert"><i className="fa-solid fa-circle-exclamation" aria-hidden="true" /> {errors.consent}</p>}
      <button className="btn-primary" type="submit">{pending ? t.sending : t.title}</button>
    </fieldset>
  </form>;
}
