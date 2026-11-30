/**
 * Step-up ("sudo") for account writes that stay in Flask. Flask answers a guarded route with
 * 403 and {"error": "step_up_required"} when the session has no recent re-authentication
 * (`sudo_required` in mielenosoitukset_fi/utils/step_up.py). The helper below re-authenticates
 * with a passkey or the password (plus an MFA code when the account has one) and then retries
 * the original request once. Pure logic, no React: StepUpDialog.tsx is the interface.
 */
import { serverMessage as byCode } from './server-messages.ts';

const stepUpBase = '/users/auth/api/v2/step-up';
export const stepUpApi = {
  options: `${stepUpBase}/options`,
  passkeyOptions: `${stepUpBase}/webauthn/options`,
  passkeyVerify: `${stepUpBase}/webauthn/verify`,
  password: `${stepUpBase}/password`,
};

// Finnish texts are the Flask settings page's own (settings.html), so both pages say the same.
export const stepUpCopy = {
  title: 'Vahvista henkilöllisyytesi',
  lead: 'Tämä toiminto vaatii tuoreen tunnistautumisen. Vahvista alla.',
  passkey: 'Vahvista passkeyllä',
  password: 'Salasana',
  passwordPlaceholder: 'Kirjoita salasana',
  totp: 'MFA-koodi',
  totpPlaceholder: '6-numeroinen koodi',
  withPassword: 'Vahvista salasanalla',
  cancel: 'Peruuta',
  working: 'Vahvistetaan…',
  passkeyFailed: 'Passkey-tunnistautuminen epäonnistui',
  passkeyFailedTryPassword: 'Passkey-tunnistautuminen epäonnistui. Yritä salasanalla.',
  passwordFailed: 'Virheellinen salasana',
  failed: 'Tunnistautuminen epäonnistui',
  optionsFailed: 'Vahvistustapoja ei saatu haettua. Yritä salasanalla.',
} as const;

export const stepUpCopyEn: Record<keyof typeof stepUpCopy, string> = {
  title: 'Confirm your identity',
  lead: 'This action needs a fresh sign-in. Confirm below.',
  passkey: 'Confirm with a passkey',
  password: 'Password',
  passwordPlaceholder: 'Enter your password',
  totp: 'MFA code',
  totpPlaceholder: '6-digit code',
  withPassword: 'Confirm with password',
  cancel: 'Cancel',
  working: 'Confirming…',
  passkeyFailed: 'Passkey confirmation failed',
  passkeyFailedTryPassword: 'Passkey confirmation failed. Try your password.',
  passwordFailed: 'Wrong password',
  failed: 'Confirmation failed',
  optionsFailed: 'The confirmation methods could not be loaded. Try your password.',
};

/** The dialog exists only in the browser, so the document language decides; Finnish unless it says `en`. */
export const stepUpText = (): Record<keyof typeof stepUpCopy, string> =>
  typeof document !== 'undefined' && document.documentElement.lang === 'en' ? stepUpCopyEn : stepUpCopy;

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value);

/** True for the one answer that asks for step-up: status 403 and `error: "step_up_required"`. */
export function isStepUpRequired(status: number, body: unknown): boolean {
  return status === 403 && isObject(body) && body.error === 'step_up_required';
}

/** Reads the answer without consuming it, so the caller can still read the body. A non-JSON answer is `null`. */
export async function needsStepUp(response: Response): Promise<boolean> {
  if (response.status !== 403) return false;
  let body: unknown = null;
  try { body = await response.clone().json(); } catch { /* a non-JSON 403 is an ordinary refusal */ }
  return isStepUpRequired(response.status, body);
}

export type StepUpMethods = { passkey: boolean; password: boolean; requiresTotp: boolean };

/** What `/step-up/options` offers. A malformed answer still allows the password, which Flask always accepts. */
export function readStepUpMethods(body: unknown, passkeySupported: boolean): StepUpMethods {
  const list = isObject(body) && Array.isArray(body.methods) ? body.methods.filter(isObject) : [];
  return {
    passkey: passkeySupported && list.some(method => method.type === 'webauthn'),
    password: true,
    requiresTotp: list.some(method => method.type === 'password_totp' && method.requires_totp === true),
  };
}

/** The JSON body for `/step-up/password`; the MFA code is sent only when one was typed. */
export function passwordStepUpPayload(password: string, totp: string) {
  const code = totp.trim();
  return { password, ...(code ? { totp_code: code } : {}) };
}

/**
 * Runs `request`; when Flask asks for step-up, calls `askUser` (which resolves true once the user
 * re-authenticated) and runs `request` once more. Resolves `null` when the user cancels.
 */
export async function runWithStepUp(request: () => Promise<Response>, askUser: () => Promise<boolean>): Promise<Response | null> {
  const first = await request();
  if (!(await needsStepUp(first))) return first;
  if (!(await askUser())) return null;
  return request();
}

// WebAuthn ceremony helpers, ported from static/js/webauthn.js. The server sends binary values as base64url.

export function bufferToBase64Url(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let text = '';
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export function base64UrlToBuffer(value: string): ArrayBuffer {
  const base = value.replace(/-/g, '+').replace(/_/g, '/');
  const binary = atob(base + (base.length % 4 ? '='.repeat(4 - (base.length % 4)) : ''));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

/** Server options (base64url strings) to the shape `navigator.credentials.get` needs. */
export function decodePublicKeyOptions(options: unknown): PublicKeyCredentialRequestOptions {
  const copy = JSON.parse(JSON.stringify(options)) as Record<string, unknown>;
  if (typeof copy.challenge === 'string') copy.challenge = base64UrlToBuffer(copy.challenge);
  for (const key of ['allowCredentials', 'excludeCredentials']) {
    const list = copy[key];
    if (Array.isArray(list)) copy[key] = list.map(item => isObject(item) && typeof item.id === 'string' ? { ...item, id: base64UrlToBuffer(item.id) } : item);
  }
  return copy as unknown as PublicKeyCredentialRequestOptions;
}

/** The assertion as JSON for `/step-up/webauthn/verify`. */
export function formatAssertionCredential(credential: PublicKeyCredential) {
  const response = credential.response as AuthenticatorAssertionResponse;
  return {
    id: credential.id,
    rawId: credential.rawId ? bufferToBase64Url(credential.rawId) : credential.id,
    type: credential.type,
    response: {
      clientDataJSON: bufferToBase64Url(response.clientDataJSON),
      authenticatorData: bufferToBase64Url(response.authenticatorData),
      signature: bufferToBase64Url(response.signature),
      userHandle: response.userHandle ? bufferToBase64Url(response.userHandle) : null,
    },
  };
}

export type StepUpResult = { ok: true } | { ok: false; message: string };

const postJson = (url: string, payload: unknown, fetcher: typeof fetch) =>
  fetcher(url, { method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(payload ?? {}) });

async function readJson(response: Response): Promise<Record<string, unknown>> {
  try { const body: unknown = await response.json(); return isObject(body) ? body : {}; } catch { return {}; }
}

const serverMessage = (body: Record<string, unknown>, fallback: string) => {
  const text = typeof body.message === 'string' && body.message ? body.message.slice(0, 300) : fallback;
  return byCode(typeof document === 'undefined' ? 'fi' : document.documentElement.lang, body.code, text);
};

/** Asks which methods the account can step up with. */
export async function fetchStepUpMethods(passkeySupported: boolean, fetcher: typeof fetch = fetch): Promise<StepUpMethods | null> {
  try {
    const response = await postJson(stepUpApi.options, {}, fetcher);
    return response.ok ? readStepUpMethods(await readJson(response), passkeySupported) : null;
  } catch { return null; }
}

/** Step up with the password, and the MFA code when the account has MFA. */
export async function stepUpWithPassword(password: string, totp: string, fetcher: typeof fetch = fetch): Promise<StepUpResult> {
  try {
    const response = await postJson(stepUpApi.password, passwordStepUpPayload(password, totp), fetcher);
    const body = await readJson(response);
    if (response.ok && body.status === 'success') return { ok: true };
    return { ok: false, message: serverMessage(body, stepUpText().passwordFailed) };
  } catch { return { ok: false, message: stepUpText().failed }; }
}

/** Step up with a passkey: options, `navigator.credentials.get`, verify. `getCredential` is injectable for tests. */
export async function stepUpWithPasskey(
  fetcher: typeof fetch = fetch,
  getCredential: (options: CredentialRequestOptions) => Promise<Credential | null> = options => navigator.credentials.get(options),
): Promise<StepUpResult> {
  try {
    const optionsResponse = await postJson(stepUpApi.passkeyOptions, {}, fetcher);
    const optionsBody = await readJson(optionsResponse);
    if (!optionsResponse.ok || optionsBody.status !== 'success') return { ok: false, message: serverMessage(optionsBody, stepUpText().passkeyFailed) };
    const assertion = await getCredential({ publicKey: decodePublicKeyOptions(optionsBody.options) });
    if (!assertion) return { ok: false, message: stepUpText().passkeyFailedTryPassword };
    const verifyResponse = await postJson(stepUpApi.passkeyVerify, { credential: formatAssertionCredential(assertion as PublicKeyCredential) }, fetcher);
    const verifyBody = await readJson(verifyResponse);
    if (verifyResponse.ok && verifyBody.status === 'success') return { ok: true };
    return { ok: false, message: serverMessage(verifyBody, stepUpText().passkeyFailed) };
  } catch { return { ok: false, message: stepUpText().passkeyFailedTryPassword }; }
}

type Focusable = { isConnected: boolean; disabled?: boolean; focus: (options?: FocusOptions) => void };

/**
 * The control to return focus to after the dialog. Normally the focused element; but Safari (and
 * Firefox on macOS) do not focus a button on a mouse click, so the page body is focused then and
 * the caller's `fallback` (the button that sent the form) is used instead.
 */
export function pickFocusReturn<T>(active: T | null, body: T | null, fallback: T | null = null): T | null {
  return active && active !== body ? active : fallback;
}

/**
 * Returns focus to the control that started a request. That control is disabled while the request
 * runs and the caller re-enables it in a later render, so one frame is not enough: wait, frame by
 * frame, until it is enabled (at most `maxFrames`), then focus it. A control that left the page is skipped.
 * `schedule` is injectable for tests.
 */
export function restoreFocusWhenEnabled(target: Focusable | null, schedule: (callback: () => void) => void = callback => { requestAnimationFrame(callback); }, maxFrames = 60): void {
  if (!target) return;
  let frames = 0;
  const tick = () => {
    if (!target.isConnected) return;
    if (!target.disabled) { target.focus({ preventScroll: true }); return; }
    if (++frames < maxFrames) schedule(tick);
  };
  schedule(tick);
}
