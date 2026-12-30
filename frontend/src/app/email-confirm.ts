// E-mail address confirmation page, /users/auth/confirm_email/<token>. Opening the link
// only shows a button; the POST to Go does the write, so a mail scanner or link
// preview cannot confirm an account. The copy is Flask's flash messages for this route.
import type { AppLocale } from './config';
export const emailConfirmPath = '/api/account/confirm-email';
/** A signed JWT: three base64url parts, at most a little over 2 KB. */
export const emailConfirmTokenPattern = /^[A-Za-z0-9_-]{1,1000}\.[A-Za-z0-9_-]{1,1000}\.[A-Za-z0-9_-]{1,1000}$/;
/** Route-level shape: the dots are allowed, the parts are checked by Go. */
export const emailConfirmRoutePattern = /^[A-Za-z0-9_.-]{5,3100}$/;

export const emailConfirmCopy = {
  title: 'Vahvista sähköpostiosoite',
  intro: 'Vahvista sähköpostiosoitteesi painamalla painiketta. Sen jälkeen voit kirjautua sisään.',
  button: 'Vahvista sähköpostiosoite',
  working: 'Vahvistetaan…',
  confirmedTitle: 'Sähköpostiosoite on vahvistettu',
  confirmed: 'Sähköpostiosoitteesi on vahvistettu. Voit nyt kirjautua sisään.',
  login: 'Kirjaudu sisään',
  invalidTitle: 'Vahvistuslinkki ei kelpaa',
  invalid: 'Vahvistuslinkki on virheellinen tai vanhentunut.',
  invalidHelp: 'Voit pyytää uuden vahvistusviestin kirjautumissivulta.',
  notFoundTitle: 'Käyttäjää ei löytynyt',
  notFound: 'Käyttäjää ei löytynyt.',
  error: 'Vahvistus ei onnistunut. Yritä uudelleen hetken kuluttua.',
  rateLimited: 'Yrityksiä on liian monta. Odota hetki ja yritä uudelleen.',
  noscript: 'Vahvistus tarvitsee JavaScriptin. Ota JavaScript käyttöön tai kirjoita meille osoitteeseen tuki@mielenosoitukset.fi.',
} as const;

export const emailConfirmCopyEn: Record<keyof typeof emailConfirmCopy, string> = {
  title: 'Confirm your email address',
  intro: 'Press the button to confirm your email address. After that you can sign in.',
  button: 'Confirm email address',
  working: 'Confirming…',
  confirmedTitle: 'Your email address is confirmed',
  confirmed: 'Your email address has been confirmed. You can now sign in.',
  login: 'Sign in',
  invalidTitle: 'The confirmation link is not valid',
  invalid: 'The confirmation link is invalid or has expired.',
  invalidHelp: 'You can request a new confirmation message from the sign-in page.',
  notFoundTitle: 'User not found',
  notFound: 'User not found.',
  error: 'Confirmation failed. Please try again in a moment.',
  rateLimited: 'Too many attempts. Wait a moment and try again.',
  noscript: 'Confirmation needs JavaScript. Enable JavaScript or write to us at tuki@mielenosoitukset.fi.',
};
export const emailConfirmCopyFor = (locale: AppLocale): Record<keyof typeof emailConfirmCopy, string> => locale === 'en' ? emailConfirmCopyEn : emailConfirmCopy;

export type EmailConfirmOutcome = 'confirmed' | 'invalid' | 'user-not-found' | 'error' | 'rate-limited';

type Fetcher = (input: string, init: RequestInit) => Promise<Pick<Response, 'ok' | 'status' | 'json'>>;

/**
 * POSTs the token. Only Go's three verdicts end the page; a network failure, a 5xx,
 * a malformed body or a 429 is not a verdict on the link, so the button stays.
 */
export async function confirmEmail(token: string, fetcher: Fetcher = (input, init) => fetch(input, init)): Promise<EmailConfirmOutcome> {
  if (!emailConfirmTokenPattern.test(token)) return 'invalid';
  try {
    const response = await fetcher(emailConfirmPath, {
      method: 'POST', credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ token }),
    });
    if (response.status === 429) return 'rate-limited';
    const body = await response.json().catch(() => null) as { status?: unknown } | null;
    if (response.ok && body?.status === 'confirmed') return 'confirmed';
    if (response.status === 400 && body?.status === 'invalid') return 'invalid';
    if (response.status === 404 && body?.status === 'user-not-found') return 'user-not-found';
    return 'error';
  } catch {
    return 'error';
  }
}
