// Login page, GET /users/auth/login. Only the page moves to React: the password POST, the
// MFA step, throttling, the passkey API, the god flow and every redirect after sign-in stay
// in Flask, which still decides where a signed-in visitor goes (see loginLegacyLocation).
import type { AppLocale } from './config';
export const loginPath = '/users/auth/login';
export const loginApi = {
  mfaCheck: '/users/auth/2fa_check',
  smsCode: '/users/auth/sms_code',
  resendConfirmation: '/users/auth/resend_confirmation',
  passwordReset: '/users/auth/password_reset_request',
  passkeyOptions: '/users/auth/api/v2/passkeys/login/options',
  passkeyVerify: '/users/auth/api/v2/passkeys/login/verify',
};

export const loginCopy = {
  title: 'Kirjaudu sisään',
  lead: 'Kirjaudu hallitsemaan ilmoituksiasi, organisaatioitasi ja käyttäjätiliäsi.',
  passkey: 'Jatka passkeyllä',
  passkeyHint: 'Jos laitteellesi on tallennettu passkey, selain voi ehdottaa sitä myös käyttäjänimikentässä.',
  divider: 'tai salasanalla',
  username: 'Käyttäjänimi',
  usernamePlaceholder: 'Syötä käyttäjänimesi',
  password: 'Salasana',
  passwordPlaceholder: 'Syötä salasanasi',
  showPassword: 'Näytä salasana',
  remember: 'Muista minut',
  forgot: 'Unohtuiko salasana?',
  submit: 'Kirjaudu sisään',
  helpTitle: 'Tarvitsetko apua kirjautumisessa?',
  register: 'Luo uusi tili',
  resend: 'Lähetä uusi vahvistuslinkki',
  resendLead: 'Syötä sähköposti tai käyttäjänimi. Lähetämme uuden vahvistuslinkin, jos tili löytyy.',
  resendLabel: 'Sähköposti tai käyttäjänimi',
  resendSubmit: 'Lähetä linkki',
  close: 'Sulje',
  resendHint: 'Tarkista myös roskaposti. Linkki vanhenee, joten lähetämme aina uuden.',
  mfaTitle: 'Kaksivaiheinen tunnistautuminen',
  mfaLead: 'Syötä 6-numeroinen koodi todennussovelluksestasi.',
  mfaLabel: 'Vahvistuskoodi',
  mfaHint: 'Avaa todennussovelluksesi ja syötä näkyvä koodi.',
  mfaSubmit: 'Vahvista ja kirjaudu',
  sms: 'Lähetä koodi tekstiviestinä',
  smsBusy: 'Lähetetään…',
  smsHint: 'Käytä tätä, jos et pääse todennussovellukseesi. Koodi lähetetään tilillesi vahvistettuun numeroon.',
  smsSent: 'Jos tilillesi on vahvistettu puhelinnumero, lähetimme siihen koodin. Se on voimassa 5 minuuttia. Syötä se samaan kenttään.',
  smsFailed: 'Koodin lähetys epäonnistui. Kirjaudu uudelleen ja yritä hetken kuluttua.',
  back: 'Takaisin kirjautumiseen',
  unsupportedPasskey: 'Selaimesi ei tue passkey-kirjautumista.',
  loginSuccess: 'Kirjautuminen onnistui. Ohjataan eteenpäin…',
  invalidCredentials: 'Virheellinen käyttäjänimi tai salasana',
  loginError: 'Kirjautumisessa tapahtui virhe. Yritä uudelleen.',
  unverified: 'Sähköposti on vahvistamatta. Lähetimme uuden vahvistuslinkin.',
  throttled: 'Liian monta epäonnistunutta kirjautumisyritystä. Yritä uudelleen 15 minuutin kuluttua.',
  passkeyOptionsFailed: 'Passkey-asetuksia ei saatu haettua',
  passkeyFailed: 'Kirjautuminen passkeyllä epäonnistui',
};

export const loginCopyEn: Record<keyof typeof loginCopy, string> = {
  title: 'Sign in',
  lead: 'Sign in to manage your notices, organizations and account.',
  passkey: 'Continue with a passkey',
  passkeyHint: 'If a passkey is saved on your device, your browser may also suggest it in the username field.',
  divider: 'or with a password',
  username: 'Username',
  usernamePlaceholder: 'Enter your username',
  password: 'Password',
  passwordPlaceholder: 'Enter your password',
  showPassword: 'Show password',
  remember: 'Remember me',
  forgot: 'Forgot your password?',
  submit: 'Sign in',
  helpTitle: 'Need help signing in?',
  register: 'Create a new account',
  resend: 'Send a new confirmation link',
  resendLead: 'Enter your email or username. We will send a new confirmation link if the account exists.',
  resendLabel: 'Email or username',
  resendSubmit: 'Send link',
  close: 'Close',
  resendHint: 'Check your spam folder too. The link expires, so we always send a new one.',
  mfaTitle: 'Two-factor authentication',
  mfaLead: 'Enter the 6-digit code from your authenticator app.',
  mfaLabel: 'Verification code',
  mfaHint: 'Open your authenticator app and enter the code shown.',
  mfaSubmit: 'Verify and sign in',
  sms: 'Send the code by text message',
  smsBusy: 'Sending…',
  smsHint: 'Use this if you cannot reach your authenticator app. The code is sent to the verified number on your account.',
  smsSent: 'If your account has a verified phone number, we sent a code to it. It is valid for 5 minutes. Enter it in the same field.',
  smsFailed: 'Sending the code failed. Sign in again and try again in a moment.',
  back: 'Back to sign-in',
  unsupportedPasskey: 'Your browser does not support passkey sign-in.',
  loginSuccess: 'Signed in. Redirecting…',
  invalidCredentials: 'Incorrect username or password',
  loginError: 'Something went wrong while signing in. Please try again.',
  unverified: 'Your email is not confirmed. We sent you a new confirmation link.',
  throttled: 'Too many failed sign-in attempts. Try again in 15 minutes.',
  passkeyOptionsFailed: 'Could not load the passkey options',
  passkeyFailed: 'Passkey sign-in failed',
};
export const loginCopyFor = (locale: AppLocale): Record<keyof typeof loginCopy, string> => locale === 'en' ? loginCopyEn : loginCopy;

/** Same-origin path or "/". Defence in depth: Flask already normalises its own redirects. */
export function safeRedirect(value: unknown): string {
  if (typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//') || value.includes('\\')
    || /[\u0000-\u001f\u007f]/.test(value)) return '/';
  return value;
}

/**
 * Where the forms post: the login URL with only `next` and `popup` kept. `next` is always
 * present (default "/") so Flask never falls back to a target stored by an older sign-in.
 */
export function loginFormAction(search: string): string {
  const query = new URLSearchParams(search);
  const out = new URLSearchParams();
  out.set('next', query.get('next') || '/');
  if (query.get('popup') === '1') out.set('popup', '1');
  return `${loginPath}?${out}`;
}

/** The `next` sent with a passkey sign-in; Flask normalises it like the password POST. */
export function loginNext(search: string): string {
  return new URLSearchParams(search).get('next') || '/';
}

/** Flask adds mfa=1 when a verified first factor waits for its code (it still checks the session). */
export function pendingMfa(search: string): boolean {
  return new URLSearchParams(search).get('mfa') === '1';
}

/**
 * A signed-in visitor goes back to Flask's own login GET (Apache leaves legacy=1 there), which
 * redirects to the normalised `next` exactly as before.
 */
export function loginLegacyLocation(search: string): string {
  const query = new URLSearchParams(search);
  query.delete('legacy');
  query.delete('mfa');
  query.set('legacy', '1');
  return `${loginPath}?${query}`;
}

export type MfaCheck = 'mfa' | 'valid' | 'invalid' | 'throttled' | 'unverified' | 'error';

/** Reads Flask's /2fa_check answer: {enabled, valid, throttled?, unverified?}. */
export function classifyMfaCheck(status: number, value: unknown): MfaCheck {
  if (!value || typeof value !== 'object') return 'error';
  const data = value as Record<string, unknown>;
  if (data.throttled === true || status === 429) return 'throttled';
  if (data.unverified === true) return 'unverified';
  if (data.enabled === true) return 'mfa';
  if (data.valid === true) return 'valid';
  if (status >= 500) return 'error';
  return 'invalid';
}

/** True only when Flask's /2fa_check answer says the verified account may be offered an SMS code. */
export function smsOffered(value: unknown): boolean {
  return !!value && typeof value === 'object' && (value as Record<string, unknown>).sms_available === true;
}

function bufferToB64url(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let text = '';
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function b64urlToBuffer(value: string): ArrayBuffer {
  const base = value.replace(/-/g, '+').replace(/_/g, '/');
  const binary = atob(base + '='.repeat((4 - (base.length % 4)) % 4));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

/** The server sends base64url strings; WebAuthn wants buffers. */
export function decodeRequestOptions(options: unknown): PublicKeyCredentialRequestOptions {
  const copy = JSON.parse(JSON.stringify(options ?? {})) as Record<string, unknown>;
  if (typeof copy.challenge === 'string') copy.challenge = b64urlToBuffer(copy.challenge);
  if (Array.isArray(copy.allowCredentials)) {
    copy.allowCredentials = copy.allowCredentials.map(item => item && typeof item === 'object' && typeof (item as { id?: unknown }).id === 'string'
      ? { ...(item as object), id: b64urlToBuffer((item as { id: string }).id) } : item);
  }
  return copy as unknown as PublicKeyCredentialRequestOptions;
}

export function formatAssertion(credential: PublicKeyCredential) {
  const response = credential.response as AuthenticatorAssertionResponse;
  return {
    id: credential.id,
    rawId: credential.rawId ? bufferToB64url(credential.rawId) : credential.id,
    type: credential.type,
    response: {
      clientDataJSON: bufferToB64url(response.clientDataJSON),
      authenticatorData: bufferToB64url(response.authenticatorData),
      signature: bufferToB64url(response.signature),
      userHandle: response.userHandle ? bufferToB64url(response.userHandle) : null,
    },
  };
}

async function postJson(url: string, body: unknown, fetcher: typeof fetch): Promise<Record<string, unknown>> {
  const response = await fetcher(url, { method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json().catch(() => null);
  return data && typeof data === 'object' ? data as Record<string, unknown> : {};
}

/** The login half of static/js/webauthn.js, returning a same-origin redirect. */
export async function signInWithPasskey(username: string, next: string,
  extra: { mediation?: CredentialMediationRequirement; signal?: AbortSignal; locale?: AppLocale } = {}, fetcher: typeof fetch = fetch): Promise<string> {
  const words = loginCopyFor(extra.locale ?? 'fi');
  const options = await postJson(loginApi.passkeyOptions, { username }, fetcher);
  if (options.status !== 'success') throw new Error(typeof options.message === 'string' ? options.message : words.passkeyOptionsFailed);
  const request: CredentialRequestOptions = { publicKey: decodeRequestOptions(options.options) };
  if (extra.mediation) request.mediation = extra.mediation;
  if (extra.signal) request.signal = extra.signal;
  const assertion = await navigator.credentials.get(request) as PublicKeyCredential | null;
  if (!assertion) throw Object.assign(new Error(words.passkeyFailed), { name: 'NotAllowedError' });
  const verified = await postJson(loginApi.passkeyVerify, { credential: formatAssertion(assertion), next }, fetcher);
  if (verified.status !== 'success') throw new Error(typeof verified.message === 'string' ? verified.message : words.passkeyFailed);
  return safeRedirect(verified.redirect ?? '/');
}
