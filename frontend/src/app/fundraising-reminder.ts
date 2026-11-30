import type { AppLocale } from './config';
import { serverMessage } from './server-messages.ts';
import { copyFor, type Widen } from './locale.ts';

/**
 * Fundraising opening reminder: copy and request helpers. The consent text
 * version must match `reminderConsentVersion` in go-api/fundraising_reminder.go;
 * change both together with the privacy notice (docs/fundraising-reminder.md).
 */
export const reminderConsentVersion = '2026-11-13';

export const reminderPath = '/api/fundraising/reminder';

export const reminderCopy = {
  error: 'Tilausta ei voitu lähettää. Yritä uudelleen hetken kuluttua.',
  confirmTitle: 'Vahvista muistutuksen tilaus',
  confirmIntro: 'Vahvista tilaus painamalla painiketta. Sen jälkeen saat yhden viestin, kun keräys alkaa.',
  confirmButton: 'Vahvista tilaus',
  confirmed: 'Tilaus on vahvistettu. Lähetämme sinulle yhden viestin, kun keräys alkaa.',
  removeTitle: 'Poista sähköpostiosoitteesi',
  removeIntro: 'Kun painat painiketta, poistamme osoitteesi ja kaikki siihen liittyvät tiedot. Et saa enää viestejä tästä tilauksesta.',
  removeButton: 'Poista osoitteeni',
  removed: 'Osoitteesi on poistettu. Et saa enää viestejä tästä tilauksesta.',
  badLink: 'Linkki ei kelpaa. Avaa se uudelleen sähköpostiviestistä.',
} as const;

export type ReminderMode = 'vahvista' | 'peru';

/** The mode and one-time token from `?muistutus=…#t=…`. The token stays in the fragment, so it is never sent to a server or logged. */
export function readReminderLink(search: string, hash: string): { mode: ReminderMode; token: string } | null {
  const mode = new URLSearchParams(search).get('muistutus');
  if (mode !== 'vahvista' && mode !== 'peru') return null;
  const token = new URLSearchParams(hash.replace(/^#/, '')).get('t') ?? '';
  return { mode, token };
}

export type ReminderResult = { ok: boolean; status: number; message: string };

async function post(path: string, body: Record<string, unknown>, locale: AppLocale = 'fi'): Promise<ReminderResult> {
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

export const confirmReminder = (token: string, locale: AppLocale = 'fi') => post(`${reminderPath}/confirm`, { token }, locale);

export const removeReminder = (token: string, locale: AppLocale = 'fi') => post(`${reminderPath}/unsubscribe`, { token }, locale);

const reminderCopyEn: Widen<typeof reminderCopy> = {
  error: 'The subscription could not be sent. Try again in a moment.',
  confirmTitle: 'Confirm the reminder subscription',
  confirmIntro: 'Confirm the subscription by pressing the button. After that you will get one message when the fundraiser starts.',
  confirmButton: 'Confirm subscription',
  confirmed: 'The subscription is confirmed. We will send you one message when the fundraiser starts.',
  removeTitle: 'Delete your email address',
  removeIntro: 'When you press the button, we delete your address and all the data linked to it. You will no longer get messages from this subscription.',
  removeButton: 'Delete my address',
  removed: 'Your address has been deleted. You will no longer get messages from this subscription.',
  badLink: 'The link is not valid. Open it again from the email message.',
};

export const reminderCopyFor = (locale: AppLocale) => copyFor(locale, reminderCopy, reminderCopyEn);
