import { copyFor, type Widen } from './locale.ts';
import type { AppLocale } from './config';
import { serverMessage } from './server-messages.ts';
import data from '../../../mielenosoitukset_fi/utils/data/pride_banner.json';

/** The call for banner carriers is shown only while this switch in pride_banner.json is on. */
/** Keep in step with bannerConsentVersion in go-api/banner_volunteer.go. */
export const carrierConsentVersion = '2026-11-13';

export const prideVolunteerEnabled = (value: unknown = data): boolean =>
  typeof value === 'object' && value !== null && (value as { volunteer_form?: unknown }).volunteer_form === true;

export const prideVolunteerCopy = {
  navButton: 'Kanna banderollia',
  title: 'Tarvitsemme banderollin kantajia jokaiseen Prideen',
  intro: 'Haluamme, että jokaisessa Suomen Pridessa on mukana Mielenosoitukset.fi-banderolli. Siihen tarvitaan kantajia.',
  call: 'Jos haluat kantaa banderollia omalla paikkakunnallasi tai muualla, jätä yhteystietosi.',
  terms: [
    { title: 'Ilmoittautuminen ei sido', text: 'Ilmoittautumalla kerrot kiinnostuksestasi. Se ei sido sinua eikä meitä mihinkään, ja voit perua sen milloin tahansa.' },
    { title: 'Sovimme käytännön asioista yhdessä', text: 'Otamme myöhemmin yhteyttä ja sovimme kanssasi, mihin tapahtumaan banderolli menee ja miten se sinne kulkee.' },
  ],
  formTitle: 'Ilmoittaudu banderollin kantajaksi',
  legend: 'Banderollin kantajan ilmoittautuminen',
  name: 'Etunimi tai nimimerkki', namePlaceholder: 'Esimerkiksi Aino',
  email: 'Sähköposti', emailPlaceholder: 'nimi@esimerkki.fi',
  emailHint: 'Lähetämme siihen vahvistusviestin. Ilmoittautumisesi on voimassa vasta, kun olet vahvistanut sen.',
  city: 'Paikkakunta tai alue', cityPlaceholder: 'Esimerkiksi Oulu',
  pride: 'Mihin Prideen haluaisit lähteä?', pridePlaceholder: 'Tapahtuma tai paikkakunta',
  prideHint: 'Kirjoita tapahtuman nimi tai paikkakunta.', unsure: 'En tiedä vielä',
  note: 'Kerro halutessasi lisää',
  noteHint: 'Esimerkiksi milloin sinulle sopii tai miten pääset paikalle. Älä kirjoita tähän arkaluonteisia tietoja.',
  optional: '(valinnainen)',
  consent: 'Annan luvan tallentaa nimeni, sähköpostiosoitteeni ja antamani tiedot, jotta Mielenosoitukset.fi voi ottaa minuun yhteyttä banderollin kantamisesta. Voin perua luvan milloin tahansa. Tiedot poistetaan Pride-kauden jälkeen, ellen anna uutta lupaa.',
  privacyBefore: 'Käytämme tietoja vain tähän. Emme kysy puhelinnumeroa emmekä kotiosoitetta. Lue lisää ',
  privacyLink: 'tietosuojaselosteesta', privacyAfter: '.',
  submit: 'Ilmoittaudu', sending: 'Lähetetään…',
  errorTitle: (count: number) => count === 1 ? 'Lomakkeessa on yksi korjattava kohta' : `Lomakkeessa on ${count} korjattavaa kohtaa`,
  errorHelp: 'Korjaa merkityt kentät ja lähetä lomake uudelleen.',
  nameMissing: 'Kirjoita etunimi tai nimimerkki.',
  emailInvalid: 'Tarkista sähköpostiosoite. Kirjoita se muodossa nimi@esimerkki.fi.',
  consentMissing: 'Anna lupa tietojen tallentamiseen, jotta voimme ottaa yhteyttä.',
  failed: 'Lähettäminen ei onnistunut. Yritä hetken kuluttua uudelleen.',
  rateLimited: 'Yrityksiä on liian monta. Odota hetki ja yritä uudelleen.',
  unavailable: 'Ilmoittautuminen ei ole vielä käytössä.',
  doneTitle: 'Tarkista sähköpostisi',
  doneSent: 'Lähetimme vahvistusviestin osoitteeseen',
  doneConfirm: 'Vahvista ilmoittautuminen viestissä olevasta linkistä.',
  doneWait: 'Ilmoittautumisesi on voimassa vasta, kun olet vahvistanut sen. Jos viestiä ei näy muutamassa minuutissa, katso myös roskapostikansio.',
  donePromise: 'Ilmoittautuminen ei sido sinua mihinkään, ja voit perua sen milloin tahansa. Otamme yhteyttä myöhemmin ja sovimme yksityiskohdista kanssasi.',
} as const;

const prideVolunteerCopyEn: Widen<typeof prideVolunteerCopy> = {
  navButton: 'Carry the banner',
  title: 'We need banner carriers for every Pride',
  intro: 'We want the Mielenosoitukset.fi banner at every Pride in Finland. That takes carriers.',
  call: 'If you would like to carry the banner in your own city or elsewhere, leave your contact details.',
  terms: [
    { title: 'Signing up is not binding', text: 'By signing up you tell us you are interested. It does not commit you or us to anything, and you can withdraw at any time.' },
    { title: 'We agree on the practical details together', text: 'We will contact you later and agree with you which event the banner goes to and how it gets there.' },
  ],
  formTitle: 'Sign up as a banner carrier',
  legend: 'Banner carrier sign-up',
  name: 'First name or nickname', namePlaceholder: 'For example Aino',
  email: 'Email', emailPlaceholder: 'name@example.com',
  emailHint: 'We will send a confirmation message to it. Your sign-up is valid only after you confirm it.',
  city: 'City or area', cityPlaceholder: 'For example Oulu',
  pride: 'Which Pride would you like to go to?', pridePlaceholder: 'Event or city',
  prideHint: 'Write the name of the event or the city.', unsure: 'I do not know yet',
  note: 'Tell us more if you like',
  noteHint: 'For example when you are available or how you can get there. Do not write sensitive information here.',
  optional: '(optional)',
  consent: 'I consent to Mielenosoitukset.fi storing my name, email address and the information I provide so that it can contact me about carrying the banner. I can withdraw my consent at any time. The data is deleted after the Pride season unless I give new consent.',
  privacyBefore: 'We use the information only for this. We do not ask for a phone number or a home address. Read more in the ',
  privacyLink: 'privacy notice', privacyAfter: '.',
  submit: 'Sign up', sending: 'Sending…',
  errorTitle: (count: number) => count === 1 ? 'There is one thing to fix in the form' : `There are ${count} things to fix in the form`,
  errorHelp: 'Fix the marked fields and send the form again.',
  nameMissing: 'Enter a first name or nickname.',
  emailInvalid: 'Check the email address. Write it in the form name@example.com.',
  consentMissing: 'Give your consent to storing the information so that we can contact you.',
  failed: 'Sending failed. Try again in a moment.',
  rateLimited: 'Too many attempts. Wait a moment and try again.',
  unavailable: 'Signing up is not available yet.',
  doneTitle: 'Check your email',
  doneSent: 'We sent a confirmation message to',
  doneConfirm: 'Confirm your sign-up with the link in the message.',
  doneWait: 'Your sign-up is valid only after you confirm it. If the message does not show up in a few minutes, check your spam folder too.',
  donePromise: 'Signing up does not commit you to anything, and you can withdraw at any time. We will contact you later to agree on the details.',
};

export const prideVolunteerCopyFor = (locale: AppLocale) => copyFor(locale, prideVolunteerCopy, prideVolunteerCopyEn);

export interface VolunteerInput { name: string; email: string; city: string; pride: string; unsure: boolean; note: string; consent: boolean; website: string }
export type VolunteerField = 'name' | 'email' | 'consent';
export type VolunteerResult = { ok: true } | { ok: false; message?: string };

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Required fields only; everything else is optional free text. */
export function validateVolunteer(input: Pick<VolunteerInput, 'name' | 'email' | 'consent'>, locale: AppLocale = 'fi'): Partial<Record<VolunteerField, string>> {
  const c = prideVolunteerCopyFor(locale);
  const errors: Partial<Record<VolunteerField, string>> = {};
  if (!input.name.trim()) errors.name = c.nameMissing;
  const email = input.email.trim();
  if (!email || email.length > 254 || !EMAIL.test(email)) errors.email = c.emailInvalid;
  if (!input.consent) errors.consent = c.consentMissing;
  return errors;
}

export const carrierPath = '/api/pride-banner/volunteer';

async function post(path: string, body: Record<string, unknown>, locale: AppLocale = 'fi'): Promise<{ ok: boolean; status: number; message: string }> {
  try {
    const response = await fetch(path, {
      method: 'POST', credentials: 'omit', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({})) as { message?: unknown; code?: unknown };
    return { ok: response.ok, status: response.status, message: typeof data.message === 'string' ? serverMessage(locale, data.code, data.message) : '' };
  } catch {
    return { ok: false, status: 0, message: '' };
  }
}

/**
 * Posts the signup to the Go API (docs/pride-banner-volunteers.md). The answer is the same for a new,
 * a pending and an already registered address, so the page never says which one it was.
 */
export async function signUpBannerCarrier(input: VolunteerInput, locale: AppLocale = 'fi'): Promise<VolunteerResult> {
  const c = prideVolunteerCopyFor(locale);
  const result = await post(carrierPath, {
    name: input.name, email: input.email, city: input.city, pride: input.pride, unsure: input.unsure,
    note: input.note, consent: true, locale, website: input.website,
  }, locale);
  if (result.ok) return { ok: true };
  if (result.status === 404) return { ok: false, message: c.unavailable };
  if (result.status === 429) return { ok: false, message: c.rateLimited };
  if (result.status === 400 && result.message) return { ok: false, message: result.message };
  return { ok: false, message: c.failed };
}

export type CarrierLinkMode = 'vahvista' | 'peru';

/** The mode and one-time token from `?kantaja=…#t=…`. The token stays in the fragment, so it is never sent to a server or logged. */
export function readCarrierLink(search: string, hash: string): { mode: CarrierLinkMode; token: string } | null {
  const mode = new URLSearchParams(search).get('kantaja');
  if (mode !== 'vahvista' && mode !== 'peru') return null;
  return { mode, token: new URLSearchParams(hash.replace(/^#/, '')).get('t') ?? '' };
}

export const confirmCarrier = (token: string, locale: AppLocale = 'fi') => post(`${carrierPath}/confirm`, { token }, locale);
export const removeCarrier = (token: string, locale: AppLocale = 'fi') => post(`${carrierPath}/unsubscribe`, { token }, locale);

export const carrierLinkCopy = {
  confirmTitle: 'Vahvista ilmoittautumisesi',
  confirmIntro: 'Vahvista ilmoittautuminen banderollin kantajaksi painamalla painiketta. Otamme sinuun myöhemmin yhteyttä ja sovimme yksityiskohdista kanssasi.',
  confirmButton: 'Vahvista ilmoittautuminen',
  confirmed: 'Kiitos, ilmoittautumisesi on vahvistettu. Otamme sinuun myöhemmin yhteyttä. Voit perua ilmoittautumisen milloin tahansa viestissä olevasta linkistä.',
  removeTitle: 'Poista tietosi',
  removeIntro: 'Kun painat painiketta, poistamme ilmoittautumisesi ja kaikki siihen liittyvät tiedot. Et saa enää viestejä banderollin kantamisesta.',
  removeButton: 'Poista tietoni',
  removed: 'Tietosi on poistettu. Et saa enää viestejä banderollin kantamisesta.',
  badLink: 'Linkki ei kelpaa. Avaa se uudelleen sähköpostiviestistä.',
  expired: 'Linkki on vanhentunut tai jo käytetty. Jos olet jo vahvistanut ilmoittautumisen, sinun ei tarvitse tehdä mitään. Muuten voit ilmoittautua uudelleen lomakkeella.',
  error: 'Toiminto ei onnistunut. Yritä uudelleen hetken kuluttua.',
} as const;

const carrierLinkCopyEn: Widen<typeof carrierLinkCopy> = {
  confirmTitle: 'Confirm your sign-up',
  confirmIntro: 'Confirm your sign-up as a banner carrier by pressing the button. We will contact you later to agree on the details.',
  confirmButton: 'Confirm sign-up',
  confirmed: 'Thank you, your sign-up is confirmed. We will contact you later. You can withdraw your sign-up at any time with the link in the message.',
  removeTitle: 'Delete your data',
  removeIntro: 'When you press the button, we delete your sign-up and all the information linked to it. You will no longer get messages about carrying the banner.',
  removeButton: 'Delete my data',
  removed: 'Your data has been deleted. You will no longer get messages about carrying the banner.',
  badLink: 'The link is not valid. Open it again from the email message.',
  expired: 'The link has expired or has already been used. If you have already confirmed your sign-up, you do not need to do anything. Otherwise you can sign up again with the form.',
  error: 'The action failed. Try again in a moment.',
};

export const carrierLinkCopyFor = (locale: AppLocale) => copyFor(locale, carrierLinkCopy, carrierLinkCopyEn);
