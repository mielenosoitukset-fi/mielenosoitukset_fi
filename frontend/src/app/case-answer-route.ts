import { formatClock, formatDateLocale } from './format-date.ts';
// Submitter's private answer page, GET /vastaa#<token> (issue #976; older mails use /vastaa/<token>). The page is only a shell:
// the link check, the visible messages and the answer itself go through POST JSON calls to
// Flask, so a GET by a link scanner or prefetcher never records or changes anything.
export const caseAnswerPattern = /^\/vastaa(?:\/([A-Za-z0-9_-]{20,128}))?$/;
export const caseAnswerTokenPattern = /^[A-Za-z0-9_-]{20,128}$/;
export const caseAnswerStatusApi = '/api/case-answer/status';
export const caseAnswerReplyApi = '/api/case-answer/reply';
export const caseAnswerNewLinkApi = '/api/case-answer/new-link';
export const caseAnswerMaxLength = 2000;

export const caseAnswerCopy = {
  title: 'Vastaa viestiin',
  lead: 'Ilmoituksesi käsittelijä on lähettänyt sinulle viestin. Voit vastata siihen tässä.',
  checking: 'Tarkistetaan linkkiä…',
  checkFailed: 'Linkkiä ei voitu tarkistaa. Yritä hetken kuluttua uudelleen.',
  refusedLead: 'Tämä linkki ei toimi.',
  refusedHint: 'Pyydä uusi linkki ilmoituksesi käsittelijältä.',
  replaced: 'Tämä linkki on korvattu uudemmalla. Käytä uusinta sähköpostia tai pyydä uusi linkki.',
  closedLink: 'Ilmoituksen käsittely on päättynyt, eikä tähän linkkiin voi enää vastata.',
  resendHint: 'Voit pyytää uuden linkin ilmoitukseen tallennettuun sähköpostiosoitteeseen.',
  resend: 'Lähetä uusi linkki sähköpostiini',
  resending: 'Lähetetään…',
  resent: 'Uusi linkki on lähetetty sähköpostiisi. Tarkista myös roskaposti.',
  resendFailed: 'Uutta linkkiä ei voitu lähettää. Yritä hetken kuluttua uudelleen.',
  statusPrefix: 'Tila:',
  invalid: 'Linkkiä ei tunnistettu.',
  revoked: 'Linkki on peruttu. Pyydä tarvittaessa uusi linkki ylläpidolta.',
  expired: 'Linkki on vanhentunut. Pyydä tarvittaessa uusi linkki ylläpidolta.',
  private: 'Tämä sivu on henkilökohtainen. Älä jaa linkkiä muille.',
  statusLabel: 'Ilmoituksen tila',
  messages: 'Viestit',
  question: 'Viesti ylläpidolta',
  answer: 'Sinun vastauksesi',
  replyLabel: 'Vastauksesi',
  replyHelp: 'Kirjoita vastaus tavallisena tekstinä. Enintään 2000 merkkiä.',
  submit: 'Lähetä vastaus',
  sending: 'Lähetetään…',
  sent: 'Vastaus lähetetty. Käsittelijä saa siitä ilmoituksen.',
  sendFailed: 'Vastausta ei voitu lähettää. Tarkista teksti ja yritä uudelleen.',
  empty: 'Kirjoita vastaus ennen lähettämistä.',
  cannotReply: 'Tähän ilmoitukseen ei voi enää vastata.',
  deadlineNote: 'Vastaaminen ei muuta ilmoituksen käsittelyaikaa.',
  validUntil: 'Linkki on voimassa',
  validUntilEnd: 'asti.',
  statuses: {
    awaiting_answer: 'Odottaa vastaustasi',
    in_review: 'Käsittelyssä',
    approved: 'Hyväksytty ja julkaistu',
    rejected: 'Hylätty',
    cancelled: 'Peruttu',
    closed: 'Käsittely päättynyt',
  } as Record<string, string>,
};

export const caseAnswerCopyEn: typeof caseAnswerCopy = {
  title: 'Reply to the message',
  lead: 'The person handling your submission has sent you a message. You can reply to it here.',
  checking: 'Checking the link…',
  checkFailed: 'The link could not be checked. Try again in a moment.',
  refusedLead: 'This link does not work.',
  refusedHint: 'Ask the person handling your submission for a new link.',
  replaced: 'This link has been replaced by a newer one. Use the latest email or request a new link.',
  closedLink: 'The handling of the submission has ended and this link can no longer be used to reply.',
  resendHint: 'You can request a new link to the email address saved with the submission.',
  resend: 'Send a new link to my email',
  resending: 'Sending…',
  resent: 'A new link has been sent to your email. Check your spam folder too.',
  resendFailed: 'A new link could not be sent. Try again in a moment.',
  statusPrefix: 'Status:',
  invalid: 'The link was not recognised.',
  revoked: 'The link has been cancelled. If needed, ask the administrators for a new link.',
  expired: 'The link has expired. If needed, ask the administrators for a new link.',
  private: 'This page is personal. Do not share the link with others.',
  statusLabel: 'Submission status',
  messages: 'Messages',
  question: 'Message from the administrators',
  answer: 'Your reply',
  replyLabel: 'Your reply',
  replyHelp: 'Write the reply as plain text. At most 2000 characters.',
  submit: 'Send reply',
  sending: 'Sending…',
  sent: 'Reply sent. The handler is notified.',
  sendFailed: 'The reply could not be sent. Check the text and try again.',
  empty: 'Write a reply before sending.',
  cannotReply: 'This submission can no longer be replied to.',
  deadlineNote: 'Replying does not change the processing time of the submission.',
  validUntil: 'The link is valid until',
  validUntilEnd: '',
  statuses: {
    awaiting_answer: 'Waiting for your reply',
    in_review: 'Under review',
    approved: 'Approved and published',
    rejected: 'Rejected',
    cancelled: 'Cancelled',
    closed: 'Handling ended',
  },
};
export const caseAnswerCopyFor = (locale: string = 'fi'): typeof caseAnswerCopy => locale === 'en' ? caseAnswerCopyEn : caseAnswerCopy;

export type CaseAnswerMessage = { direction: 'out' | 'in'; body: string; created_at: string | null };
export type CaseAnswerView = {
  status: string;
  demo: { title: string; date: string; city: string };
  messages: CaseAnswerMessage[];
  can_reply: boolean;
  expires_at: string | null;
};
export type CaseAnswerState =
  | { state: 'checking' }
  | { state: 'unavailable' }
  | { state: 'refused'; reason: 'invalid' | 'revoked' | 'expired' | 'replaced' | 'closed' }
  | { state: 'ready'; view: CaseAnswerView };

/** The token of an older /vastaa/<token> link, '' for /vastaa (the token is then in the URL fragment), null for other paths. */
export function tokenFromPath(path: string): string | null {
  const match = caseAnswerPattern.exec(path);
  return match ? match[1] ?? '' : null;
}

/** Reads the status answer. Anything unexpected is "unavailable", never a refused link. */
export function readCaseAnswer(status: number, body: unknown): CaseAnswerState {
  const data = body && typeof body === 'object' ? body as Record<string, unknown> : null;
  if (status === 200 && data?.ok === true && Array.isArray(data.messages) && typeof data.status === 'string') {
    const messages = (data.messages as unknown[]).flatMap((entry): CaseAnswerMessage[] => {
      const item = entry as Partial<CaseAnswerMessage> | null;
      return item && (item.direction === 'out' || item.direction === 'in') && typeof item.body === 'string'
        ? [{ direction: item.direction, body: item.body, created_at: typeof item.created_at === 'string' ? item.created_at : null }] : [];
    });
    const demo = (data.demo ?? {}) as Record<string, unknown>;
    return { state: 'ready', view: {
      status: data.status, messages, can_reply: data.can_reply === true,
      expires_at: typeof data.expires_at === 'string' ? data.expires_at : null,
      demo: { title: String(demo.title ?? ''), date: String(demo.date ?? ''), city: String(demo.city ?? '') },
    } };
  }
  const error = data?.error;
  if ((status === 404 || status === 410) && (error === 'invalid' || error === 'revoked' || error === 'expired' || error === 'replaced' || error === 'closed')) {
    return { state: 'refused', reason: error };
  }
  return { state: 'unavailable' };
}

export function newRequestId(): string {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
}

export function formatDate(value: string, locale: string = 'fi'): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!match) return value;
  if (locale === 'en') return formatDateLocale('en', Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  return `${Number(match[3])}.${Number(match[2])}.${match[1]}`;
}

export function formatTime(value: string | null, locale: string = 'fi'): string {
  if (!value) return '';
  const date = new Date(value.endsWith('Z') ? value : `${value}Z`);
  if (Number.isNaN(date.getTime())) return '';
  if (locale === 'en') return `${formatDateLocale('en', date.getTime(), 'Europe/Helsinki')}, ${formatClock(date, 'Europe/Helsinki')}`;
  return date.toLocaleString('fi-FI', { timeZone: 'Europe/Helsinki', dateStyle: 'short', timeStyle: 'short' });
}
