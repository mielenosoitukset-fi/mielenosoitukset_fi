import type { AppLocale } from './config';
import { serverMessage } from './server-messages.ts';
import { copyFor, type Widen } from './locale.ts';
/**
 * Client for the opening interest list (docs/campaign-opening-interest.md). The Go API stores
 * the signup and consumes the one-time links; the answer is the same for a new, a pending and an
 * already registered address, so the page never says which one it was.
 */
export type OpeningInterest = {
  email: string; city: string; consent: boolean;
  willingToPay: '' | 'yes' | 'maybe' | 'no'; priceBand: '' | 'under10' | '10to20' | 'over20'; website: string;
};

export type OpeningResult = { ok: true } | { ok: false; message: string };

export const openingPath = '/api/campaign-opening/interest';

export const openingCopy = {
  invalidEmail: 'Tarkista sähköpostiosoite. Siinä pitää olla @-merkki ja verkkotunnus.',
  consentRequired: 'Anna suostumus, niin voimme lähettää viestit.',
  notOpen: 'Ilmoittautuminen ei ole vielä käytössä. Tietojasi ei ole lähetetty.',
  rateLimited: 'Yrityksiä on liian monta. Odota hetki ja yritä uudelleen.',
  failed: 'Ilmoittautuminen epäonnistui. Yritä uudelleen.',
} as const;

const openingCopyEn: Widen<typeof openingCopy> = {
  invalidEmail: 'Check the email address. It must contain an @ sign and a domain name.',
  consentRequired: 'Give your consent so that we can send the messages.',
  notOpen: 'Signing up is not available yet. Your details have not been sent.',
  rateLimited: 'Too many attempts. Wait a moment and try again.',
  failed: 'Signing up failed. Try again.',
};

export const openingCopyFor = (locale: AppLocale) => copyFor(locale, openingCopy, openingCopyEn);

export const emailLooksValid = (value: string) => value.trim().length <= 254 && /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(value.trim());

async function post(path: string, body: Record<string, unknown>, locale: AppLocale = 'fi'): Promise<{ ok: boolean; status: number; message: string }> {
  try {
    const response = await fetch(path, {
      method: 'POST', credentials: 'omit', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({})) as { message?: unknown; code?: unknown };
    return { ok: response.ok, status: response.status, message: typeof data.message === 'string' ? serverMessage(locale, data.code, data.message) : '' };
  } catch {
    return { ok: false, status: 0, message: '' };
  }
}

export async function submitOpeningInterest(interest: OpeningInterest, locale: AppLocale = 'fi'): Promise<OpeningResult> {
  const openingCopy = openingCopyFor(locale);
  const result = await post(openingPath, {
    email: interest.email, city: interest.city, willing: interest.willingToPay, band: interest.priceBand,
    consent: true, locale, website: interest.website,
  }, locale);
  if (result.ok) return { ok: true };
  if (result.status === 404) return { ok: false, message: openingCopy.notOpen };
  if (result.status === 429) return { ok: false, message: openingCopy.rateLimited };
  if (result.status === 400 && result.message) return { ok: false, message: result.message };
  return { ok: false, message: openingCopy.failed };
}

export type OpeningLinkMode = 'vahvista' | 'peru';

/** The mode and one-time token from `?avajaiset=...#t=...`. The token stays in the fragment, so it is never sent to a server or logged. */
export function readOpeningLink(search: string, hash: string): { mode: OpeningLinkMode; token: string } | null {
  const mode = new URLSearchParams(search).get('avajaiset');
  if (mode !== 'vahvista' && mode !== 'peru') return null;
  return { mode, token: new URLSearchParams(hash.replace(/^#/, '')).get('t') ?? '' };
}

export const confirmOpening = (token: string, locale: AppLocale = 'fi') => post(`${openingPath}/confirm`, { token }, locale);
export const removeOpening = (token: string, locale: AppLocale = 'fi') => post(`${openingPath}/unsubscribe`, { token }, locale);

export const openingLinkCopy = {
  confirmTitle: 'Vahvista ilmoittautumisesi',
  confirmIntro: 'Vahvista ilmoittautuminen kampanjan avajaisiin painamalla painiketta. Kerromme paikan, kun se varmistuu.',
  confirmButton: 'Vahvista ilmoittautuminen',
  confirmed: 'Ilmoittautuminen on vahvistettu. Kiitos. Kerromme paikan, kun se varmistuu. Voit perua ilmoittautumisen milloin tahansa viestin linkistä.',
  removeTitle: 'Poista tietosi',
  removeIntro: 'Kun painat painiketta, poistamme ilmoittautumisesi ja kaikki siihen liittyvät tiedot. Et saa enää viestejä avajaisista.',
  removeButton: 'Poista tietoni',
  removed: 'Tietosi on poistettu. Et saa enää viestejä avajaisista.',
  badLink: 'Linkki ei kelpaa. Avaa se uudelleen sähköpostiviestistä.',
  removeExpired: 'Linkki on jo käytetty tai vanhentunut. Tietosi on todennäköisesti jo poistettu.',
  doneConfirmTitle: 'Ilmoittautuminen on vahvistettu',
  doneRemoveTitle: 'Tietosi on poistettu',
  expired: 'Linkki on vanhentunut tai jo käytetty. Jos olet jo vahvistanut ilmoittautumisen, sinun ei tarvitse tehdä mitään. Muuten voit ilmoittautua uudelleen lomakkeella.',
  error: 'Toiminto ei onnistunut. Yritä uudelleen hetken kuluttua.',
} as const;

const openingLinkCopyEn: Widen<typeof openingLinkCopy> = {
  confirmTitle: 'Confirm your sign-up',
  confirmIntro: 'Confirm your sign-up for the campaign opening event by pressing the button. We will tell you the venue when it is confirmed.',
  confirmButton: 'Confirm sign-up',
  confirmed: 'Your sign-up is confirmed. Thank you. We will tell you the venue when it is confirmed. You can withdraw your sign-up at any time with the link in the message.',
  removeTitle: 'Delete your data',
  removeIntro: 'When you press the button, we delete your sign-up and all the data linked to it. You will no longer get messages about the opening event.',
  removeButton: 'Delete my data',
  removed: 'Your data has been deleted. You will no longer get messages about the opening event.',
  badLink: 'The link is not valid. Open it again from the email message.',
  removeExpired: 'The link has already been used or has expired. Your data has probably already been deleted.',
  doneConfirmTitle: 'Sign-up confirmed',
  doneRemoveTitle: 'Your data has been deleted',
  expired: 'The link has expired or has already been used. If you have already confirmed your sign-up, you do not need to do anything. Otherwise you can sign up again with the form.',
  error: 'The action failed. Try again in a moment.',
};

export const openingLinkCopyFor = (locale: AppLocale) => copyFor(locale, openingLinkCopy, openingLinkCopyEn);
