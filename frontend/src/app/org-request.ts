/** Request helpers for the organization request pages, kept free of React and CSS so Node can test them. */
import { orgRequestStatusReadPath } from './org-request-route.ts';
import type { OrgRequestSummary } from './org-request-route.ts';
import type { AppLocale } from './config.ts';
import { answerMessage } from './server-messages.ts';

/** The ?kutsu= token of an invitation mail, or '' when it does not look like one. */
export function invitationToken(search: string): string {
  const token = new URLSearchParams(search).get('kutsu') ?? '';
  return /^[A-Za-z0-9_-]{16,64}$/.test(token) ? token : '';
}

/** Splits the links field: one address per line, or separated by spaces or commas. */
export function splitLinks(value: string): string[] {
  return value.split(/[\s,]+/).map(item => item.trim()).filter(Boolean).slice(0, 5);
}

/** The JSON body Go reads (go-api/org_request.go, orgRequestInput). */
export function orgRequestBody(form: FormData, startedAt: number, invitation = '') {
  const represents = form.get('represents') === 'yes';
  const access = represents ? String(form.get('access') ?? '') : '';
  return {
    represents,
    organization_name: String(form.get('organization_name') ?? ''),
    organization_email: String(form.get('organization_email') ?? ''),
    links: splitLinks(String(form.get('links') ?? '')),
    business_id: String(form.get('business_id') ?? ''),
    city: String(form.get('city') ?? '').trim(),
    description: String(form.get('description') ?? ''),
    applicant_name: String(form.get('applicant_name') ?? ''),
    applicant_email: String(form.get('applicant_email') ?? ''),
    applicant_role: represents ? String(form.get('applicant_role') ?? '') : '',
    access,
    invite_email: access === 'invite' ? String(form.get('invite_email') ?? '') : '',
    onboarding: form.get('onboarding') === 'on',
    consent: form.get('consent') === 'on',
    homepage: String(form.get('homepage') ?? ''),
    started_at: startedAt,
    invitation,
  };
}

export type OrgRequestState =
  | { kind: 'loading' }
  | { kind: 'missing' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; request: OrgRequestSummary };

/** The token from the link's fragment, or '' when it does not look like one. */
export function statusToken(hash: string): string {
  const token = hash.replace(/^#/, '');
  return /^[A-Za-z0-9_-]{16,64}$/.test(token) ? token : '';
}

export async function readStatus(token: string, fetcher: typeof fetch = fetch, locale: AppLocale = 'fi'): Promise<OrgRequestState> {
  const en = locale === 'en';
  try {
    const response = await fetcher(orgRequestStatusReadPath, {
      method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify({ token }),
    });
    const data = await response.json().catch(() => ({}));
    if (response.ok && data.success && data.request) return { kind: 'ready', request: data.request as OrgRequestSummary };
    if (response.status === 404) return { kind: 'missing' };
    return { kind: 'error', message: answerMessage(locale, data, en ? 'The application status could not be loaded. Try again.' : 'Hakemuksen tilaa ei voitu hakea. Yritä uudelleen.') };
  } catch {
    return { kind: 'error', message: en ? 'The application status could not be loaded. Check your connection and try again.' : 'Hakemuksen tilaa ei voitu hakea. Tarkista yhteys ja yritä uudelleen.' };
  }
}

/** The logo the visitor picked, or null; refused when it is not a small PNG or JPEG. */
export function pickedLogo(form: FormData, locale: AppLocale = 'fi'): { file: File | null; problem: string } {
  const en = locale === 'en';
  const file = form.get('logo');
  if (!(file instanceof File) || file.size === 0) return { file: null, problem: '' };
  if (!['image/png', 'image/jpeg'].includes(file.type)) return { file: null, problem: en ? 'The logo must be a PNG or JPEG image.' : 'Logon pitää olla PNG- tai JPEG-kuva.' };
  if (file.size > 1024 * 1024) return { file: null, problem: en ? 'The logo can be at most 1 MB.' : 'Logo voi olla enintään 1 Mt.' };
  return { file, problem: '' };
}

/** JSON alone, or multipart with the JSON in "request" and the logo in "logo" (go-api/org_request.go). */
export function requestPayload(body: ReturnType<typeof orgRequestBody>, logo: File | null): { body: string | FormData; headers: Record<string, string> } {
  const headers: Record<string, string> = { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' };
  if (!logo) return { body: JSON.stringify(body), headers: { ...headers, 'Content-Type': 'application/json' } };
  const data = new FormData();
  data.append('request', JSON.stringify(body));
  data.append('logo', logo);
  return { body: data, headers };
}

/** The JSON body of the access recovery form (go-api/org_recovery.go, orgRecoveryInput). */
export function orgRecoveryBody(form: FormData, startedAt: number) {
  const need = String(form.get('need') ?? '');
  return {
    need,
    organization_name: String(form.get('organization_name') ?? ''),
    applicant_name: String(form.get('applicant_name') ?? ''),
    applicant_email: String(form.get('applicant_email') ?? ''),
    applicant_role: String(form.get('applicant_role') ?? ''),
    // Lost access names no one else; the server takes the applicant's own address.
    person_email: need === 'lost_access' ? '' : String(form.get('person_email') ?? ''),
    person_role: need === 'add_member' ? String(form.get('person_role') ?? '') : '',
    links: splitLinks(String(form.get('links') ?? '')),
    description: String(form.get('description') ?? ''),
    consent: form.get('consent') === 'on',
    homepage: String(form.get('homepage') ?? ''),
    started_at: startedAt,
  };
}
