import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { AppConfig } from './config';
import {
  caseAnswerCopyFor, caseAnswerMaxLength, caseAnswerNewLinkApi, caseAnswerReplyApi, caseAnswerStatusApi, caseAnswerTokenPattern,
  formatDate, formatTime, newRequestId, readCaseAnswer,
} from './case-answer-route';
import type { CaseAnswerState } from './case-answer-route';
import './information/information.css';
import './auth-pages/auth-pages.css';
import './auth-pages/case-answer.css';

async function post(url: string, payload: unknown, signal?: AbortSignal) {
  const response = await fetch(url, { method: 'POST', credentials: 'same-origin', cache: 'no-store', signal,
    referrerPolicy: 'no-referrer', headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload) });
  return { status: response.status, body: await response.json().catch(() => null) };
}

/** The submitter's private page: handler questions, the submitter's answers and a plain status. */
export default function CaseAnswerScreen({ config, token: pathToken }: { config: AppConfig; token: string }) {
  const copy = caseAnswerCopyFor(config.locale);
  const locale = config.locale;
  // New links keep the token in the URL fragment, which no server, log or referrer ever sees.
  const [token, setToken] = useState(pathToken);
  const [tokenRead, setTokenRead] = useState(pathToken !== '');
  const [link, setLink] = useState<CaseAnswerState>({ state: 'checking' });
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);
  const requestId = useRef(newRequestId());
  const [resend, setResend] = useState<'idle' | 'busy' | 'sent' | 'failed'>('idle');
  const resentNote = useRef<HTMLParagraphElement>(null);
  const notice = useRef<HTMLParagraphElement>(null);

  function load(signal?: AbortSignal) {
    return post(caseAnswerStatusApi, { token }, signal)
      .then(result => setLink(readCaseAnswer(result.status, result.body)))
      .catch(() => { if (!signal?.aborted) setLink({ state: 'unavailable' }); });
  }

  useEffect(() => {
    if (pathToken) return;
    const fromHash = window.location.hash.replace(/^#/, '');
    if (caseAnswerTokenPattern.test(fromHash)) setToken(fromHash);
    setTokenRead(true);
  }, [pathToken]);
  useEffect(() => {
    if (!tokenRead) return;
    if (!token) { setLink({ state: 'refused', reason: 'invalid' }); return; }
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [token, tokenRead]);
  useEffect(() => { if (resend === 'sent') resentNote.current?.focus(); }, [resend]);
  useEffect(() => { if (message) notice.current?.focus(); }, [message]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!text.trim()) { setMessage({ kind: 'error', text: copy.empty }); return; }
    setBusy(true);
    setMessage(null);
    try {
      const result = await post(caseAnswerReplyApi, { token, body: text, request_id: requestId.current });
      const body = result.body as { ok?: boolean; message?: string } | null;
      if (result.status === 200 && body?.ok) {
        setText('');
        requestId.current = newRequestId();
        setMessage({ kind: 'ok', text: copy.sent });
        await load();
      } else {
        setMessage({ kind: 'error', text: body?.message || copy.sendFailed });
      }
    } catch {
      setMessage({ kind: 'error', text: copy.sendFailed });
    } finally {
      setBusy(false);
    }
  }

  async function onResend() {
    if (resend === 'busy') return;
    setResend('busy');
    try {
      const result = await post(caseAnswerNewLinkApi, { token });
      setResend(result.status === 200 && (result.body as { ok?: boolean } | null)?.ok ? 'sent' : 'failed');
    } catch {
      setResend('failed');
    }
  }

  const view = link.state === 'ready' ? link.view : null;
  return <article className="public-page-shell information-page auth-page" aria-labelledby="case-answer-title">
    <header className="public-page-header"><div className="public-page-header__content">
      <h1 className="public-page-header__title" id="case-answer-title">{copy.title}</h1>
      <p className="public-page-header__description">{link.state === 'refused' ? copy.refusedLead : copy.lead}</p>
    </div></header>
    <p className="auth-hint" role="status">{link.state === 'checking' ? copy.checking : link.state === 'unavailable' ? copy.checkFailed : ''}</p>
    {link.state === 'refused' && <section className="public-prose-card auth-card" role="alert"><p>{link.reason === 'closed' ? copy.closedLink : copy[link.reason]}</p>
      {(link.reason === 'expired' || link.reason === 'replaced') ? <>
        <p className="auth-hint">{copy.resendHint}</p>
        {resend === 'sent' ? <p role="status" tabIndex={-1} ref={resentNote}>{copy.resent}</p> : <>
          {resend === 'failed' && <p role="status" className="case-answer-resend-error">{copy.resendFailed}</p>}
          <div className="detail-actions"><button type="button" className="detail-button detail-button--primary" aria-disabled={resend === 'busy'} aria-busy={resend === 'busy'} onClick={() => void onResend()}>{resend === 'busy' ? copy.resending : copy.resend}</button></div>
        </>}
      </> : link.reason === 'closed' ? null : <p className="auth-hint">{copy.refusedHint}</p>}
    </section>}
    {view && <>
      <section className="public-prose-card auth-card" aria-labelledby="case-answer-status">
        <h2 id="case-answer-status">{copy.statusLabel}</h2>
        {view.demo.title && <p><strong>{view.demo.title}</strong>{[formatDate(view.demo.date, locale), view.demo.city].filter(Boolean).length > 0 && ` · ${[formatDate(view.demo.date, locale), view.demo.city].filter(Boolean).join(' · ')}`}</p>}
        <p role="status">{copy.statusPrefix} <strong>{copy.statuses[view.status] ?? copy.statuses.in_review}</strong></p>
        <p className="auth-hint">{copy.deadlineNote} {copy.private}</p>
        {view.expires_at && <p className="auth-hint">{copy.validUntil} {locale === 'en' ? formatTime(view.expires_at, locale).split(',')[0] : formatTime(view.expires_at, locale).split(' ')[0]}{copy.validUntilEnd ? ` ${copy.validUntilEnd}` : '.'}</p>}
      </section>
      <section className="public-prose-card auth-card" aria-labelledby="case-answer-messages">
        <h2 id="case-answer-messages">{copy.messages}</h2>
        <ol className="case-answer-list">
          {view.messages.map((item, index) => <li key={index} className={`case-answer-message case-answer-message--${item.direction}`}>
            <p className="auth-hint"><strong>{item.direction === 'out' ? copy.question : copy.answer}</strong> {formatTime(item.created_at, locale)}</p>
            <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{item.body}</p>
          </li>)}
        </ol>
      </section>
      {message && <p ref={notice} tabIndex={-1} role={message.kind === 'error' ? 'alert' : 'status'}
        className={`case-answer-notice flash-message flash-message--inline ${message.kind === 'error' ? 'flash-error' : 'flash-success'}`}>
        <span className="flash-text">{message.text}</span></p>}
      {view.can_reply ? <form className="auth-form case-answer-form" onSubmit={onSubmit} noValidate>
        <section className="public-prose-card auth-card">
          <label htmlFor="case-answer-text">{copy.replyLabel}</label>
          <textarea id="case-answer-text" name="body" rows={6} maxLength={caseAnswerMaxLength} required value={text}
            aria-describedby="case-answer-help" aria-invalid={message?.kind === 'error' ? true : undefined} onChange={event => { setText(event.target.value); if (message?.kind === 'error') setMessage(null); }} />
          <p className="auth-hint" id="case-answer-help">{copy.replyHelp}</p>
          <div className="detail-actions">
            <button type="submit" className="detail-button detail-button--primary" disabled={busy} aria-busy={busy}>{busy ? copy.sending : copy.submit}</button>
          </div>
        </section>
      </form> : <p className="auth-hint">{copy.cannotReply}</p>}
    </>}
  </article>;
}
