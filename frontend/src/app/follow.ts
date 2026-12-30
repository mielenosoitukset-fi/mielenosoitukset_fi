import { serverMessage } from './server-messages.ts';

/**
 * Following tags and cities by e-mail: copy, link reader and request helpers
 * (docs/follow-subscriptions.md). The consent text version must match
 * `followConsentVersion` in go-api/follow_subscription.go; change both together
 * with the privacy notice.
 */
export const followConsentVersion = '2026-11-29';
export const followPagePath = '/seuraa';
export const followApiPath = '/api/follow';

export const followCopy = {
  title: 'Seuraa mielenosoituksia sähköpostilla',
  description: 'Valitse kaupunki tai aihetunniste, niin lähetämme sinulle yhteenvedon uusista mielenosoituksista.',
  intro: 'Valitse kaupunki, aihetunniste tai molemmat. Kun olet vahvistanut osoitteesi, lähetämme yhteenvedon uusista mielenosoituksista. Emme lähetä yhtä viestiä jokaisesta mielenosoituksesta.',
  formTitle: 'Tilaa yhteenveto',
  city: 'Kaupunki',
  cityNone: 'Ei valittua kaupunkia',
  tag: 'Aihetunniste',
  tagHint: 'Esimerkiksi ilmasto. Kirjoita tunniste, jota mielenosoituksissa on käytetty. Ei risuaitaa.',
  tagPlaceholder: 'ilmasto',
  email: 'Sähköpostiosoite',
  emailHint: 'Lähetämme osoitteeseen ensin vahvistusviestin.',
  frequency: 'Kuinka usein',
  weekly: 'Viikoittain',
  weeklyHint: 'Yksi yhteenveto maanantaisin. Suositeltu.',
  instant: 'Heti, kun uusia ilmestyy',
  instantHint: 'Enintään kolme viestiä päivässä. Uudet mielenosoitukset kootaan yhteen viestiin.',
  consent: 'Hyväksyn, että Mielenosoitukset.fi käyttää sähköpostiosoitettani tämän tilauksen viestien lähettämiseen. Voin lopettaa tilauksen milloin tahansa viestien linkistä.',
  privacyBefore: 'Lue lisää ',
  privacyLink: 'tietosuojaselosteesta',
  privacyAfter: '. Tilaus päättyy itsestään 24 kuukauden kuluttua viimeisestä vahvistuksesta.',
  submit: 'Tilaa',
  sending: 'Lähetetään…',
  needTarget: 'Valitse kaupunki tai kirjoita aihetunniste.',
  needEmail: 'Tarkista sähköpostiosoite.',
  needConsent: 'Hyväksy sähköpostiosoitteen käyttö ennen lähettämistä.',
  errorTitle: (count: number) => count === 1 ? 'Yksi kohta vaatii huomiota. ' : `${count} kohtaa vaatii huomiota. `,
  failed: 'Tilausta ei voitu lähettää. Yritä uudelleen hetken kuluttua.',
  doneTitle: 'Tarkista sähköpostisi',
  doneSent: 'Jos osoite on kelvollinen, lähetimme vahvistusviestin osoitteeseen',
  doneWait: 'Seuranta alkaa vasta, kun olet vahvistanut sen viestin linkistä. Linkki on voimassa 7 päivää.',
  confirmTitle: 'Vahvista seuranta',
  confirmIntro: 'Vahvista tilaus painamalla painiketta. Sen jälkeen saat yhteenvedon uusista mielenosoituksista.',
  confirmButton: 'Vahvista seuranta',
  confirmed: 'Seuranta on vahvistettu. Lähetämme sinulle yhteenvedon uusista mielenosoituksista.',
  removeTitle: 'Lopeta seuranta',
  removeIntro: 'Kun painat painiketta, poistamme osoitteesi ja kaikki siihen liittyvät seurannat. Et saa enää viestejä tästä tilauksesta.',
  removeButton: 'Poista osoitteeni',
  removed: 'Osoitteesi on poistettu. Et saa enää viestejä tästä tilauksesta.',
  badLink: 'Linkki ei kelpaa. Avaa se uudelleen sähköpostiviestistä.',
  removeBad: 'Linkki ei kelpaa, joten osoitettasi ei ole poistettu. Avaa se uudelleen sähköpostiviestistä. Jos se ei toimi, kirjoita meille osoitteeseen tuki@mielenosoitukset.fi, niin poistamme osoitteesi.',
  working: 'Odota hetki…',
  error: 'Toiminto ei onnistunut. Yritä uudelleen hetken kuluttua.',
  noscript: 'Tilaus tarvitsee JavaScriptin. Ota JavaScript käyttöön tai kirjoita meille osoitteeseen tuki@mielenosoitukset.fi.',
  honeypot: 'Jätä tämä kenttä tyhjäksi',
  home: 'Etusivulle',
} as const;

export type FollowCopy = { [K in keyof typeof followCopy]: (typeof followCopy)[K] extends string ? string : (count: number) => string };

/** English copy. Swedish keeps the Finnish copy until a translator supplies it. */
export const followCopyEn: FollowCopy = {
  title: 'Follow demonstrations by email',
  description: 'Choose a city or tag and we will send you a summary of new demonstrations.',
  intro: 'Choose a city, a tag or both. Once you have confirmed your address, we will send a summary of new demonstrations. We do not send one message per demonstration.',
  formTitle: 'Subscribe to a summary',
  city: 'City',
  cityNone: 'No city selected',
  tag: 'Tag',
  tagHint: 'For example ilmasto (climate). Enter a tag that has been used on demonstrations, without the hash sign.',
  tagPlaceholder: 'ilmasto',
  email: 'Email address',
  emailHint: 'We will first send a confirmation message to this address.',
  frequency: 'How often',
  weekly: 'Weekly',
  weeklyHint: 'One summary on Mondays. Recommended.',
  instant: 'As soon as new ones appear',
  instantHint: 'At most three messages a day. New demonstrations are combined into one message.',
  consent: 'I agree that Mielenosoitukset.fi may use my email address to send the messages of this subscription. I can stop the subscription at any time from the link in the messages.',
  privacyBefore: 'Read more in the ',
  privacyLink: 'privacy notice',
  privacyAfter: '. The subscription ends automatically 24 months after the last confirmation.',
  submit: 'Subscribe',
  sending: 'Sending…',
  needTarget: 'Choose a city or enter a tag.',
  needEmail: 'Check the email address.',
  needConsent: 'Agree to the use of your email address before submitting.',
  errorTitle: (count: number) => count === 1 ? 'One field needs attention. ' : `${count} fields need attention. `,
  failed: 'Could not send the subscription. Please try again in a moment.',
  doneTitle: 'Check your email',
  doneSent: 'If the address is valid, we sent a confirmation message to',
  doneWait: 'Following starts only after you confirm it from the link in that message. The link is valid for 7 days.',
  confirmTitle: 'Confirm following',
  confirmIntro: 'Press the button to confirm the subscription. After that you will get a summary of new demonstrations.',
  confirmButton: 'Confirm following',
  confirmed: 'Following is confirmed. We will send you a summary of new demonstrations.',
  removeTitle: 'Stop following',
  removeIntro: 'When you press the button, we will delete your address and all follows linked to it. You will no longer receive messages from this subscription.',
  removeButton: 'Delete my address',
  removed: 'Your address has been deleted. You will no longer receive messages from this subscription.',
  badLink: 'The link is not valid. Open it again from the email message.',
  removeBad: 'The link is not valid, so your address has not been removed. Open it again from the email message. If it still does not work, write to tuki@mielenosoitukset.fi and we will remove your address.',
  working: 'Please wait…',
  error: 'The action did not succeed. Please try again in a moment.',
  noscript: 'Subscribing needs JavaScript. Turn on JavaScript or write to us at tuki@mielenosoitukset.fi.',
  honeypot: 'Leave this field empty',
  home: 'Go to the front page',
};

export const followCopyFor = (locale: string = 'fi'): FollowCopy => locale === 'en' ? followCopyEn : followCopy;

/** Finnish shows the server's text; English words the answer's code itself and falls back to the page's own text. */
export const ownMessage = (copy: FollowCopy, result: FollowResult, fallback: string) =>
  copy === followCopy ? result.message || fallback : serverMessage('en', result.code, fallback);

export type FollowMode = 'vahvista' | 'peru';

/** The mode and one-time token from `?seuranta=…#t=…`. The token stays in the fragment, so it is never sent to a server or logged. */
export function readFollowLink(search: string, hash: string): { mode: FollowMode; token: string } | null {
  const mode = new URLSearchParams(search).get('seuranta');
  if (mode !== 'vahvista' && mode !== 'peru') return null;
  const token = new URLSearchParams(hash.replace(/^#/, '')).get('t') ?? '';
  return { mode, token };
}

/** Prefill from `?kaupunki=<key>&tag=<text>`; anything else is ignored. */
export function readFollowPrefill(search: string): { city: string; tag: string } {
  const params = new URLSearchParams(search);
  const city = params.get('kaupunki') ?? '';
  const tag = (params.get('tag') ?? '').replace(/^#/, '').trim().slice(0, 40);
  return { city: /^[a-z0-9-]{1,60}$/.test(city) ? city : '', tag };
}

export type FollowInput = { email: string; city: string; tag: string; frequency: 'weekly' | 'instant'; consent: boolean; website: string };
export type FollowField = 'target' | 'email' | 'consent';

export function validateFollow(input: FollowInput, copy: FollowCopy = followCopy): Partial<Record<FollowField, string>> {
  const errors: Partial<Record<FollowField, string>> = {};
  if (!input.city && !input.tag.trim()) errors.target = copy.needTarget;
  if (!/^[^\s@<>"(),:;\\[\]]+@[^\s@<>"(),:;\\[\]]+\.[^\s@<>"(),:;\\[\]]+$/.test(input.email) || input.email.length > 254) errors.email = copy.needEmail;
  if (!input.consent) errors.consent = copy.needConsent;
  return errors;
}

export type FollowResult = { ok: boolean; status: number; message: string; code?: string };

async function post(path: string, body: Record<string, unknown>): Promise<FollowResult> {
  try {
    const response = await fetch(path, {
      method: 'POST', credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({})) as { message?: unknown; code?: unknown };
    return {
      ok: response.ok, status: response.status, message: typeof data.message === 'string' ? data.message : '',
      code: typeof data.code === 'string' ? data.code : undefined,
    };
  } catch {
    return { ok: false, status: 0, message: '' };
  }
}

export function followRequestBody(input: FollowInput) {
  const follows: { kind: 'city' | 'tag'; key: string }[] = [];
  if (input.city) follows.push({ kind: 'city', key: input.city });
  const tag = input.tag.replace(/^#/, '').trim();
  if (tag) follows.push({ kind: 'tag', key: tag });
  return {
    email: input.email.trim(), follows, frequency: input.frequency, consent: input.consent,
    locale: 'fi', website: input.website,
  };
}

export const signUpFollow = (input: FollowInput) => post(followApiPath, followRequestBody(input));
export const confirmFollow = (token: string) => post(`${followApiPath}/confirm`, { token });
export const removeFollow = (token: string) => post(`${followApiPath}/unsubscribe`, { token });
