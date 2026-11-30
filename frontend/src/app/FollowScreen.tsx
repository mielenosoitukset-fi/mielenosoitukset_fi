import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { cityCatalog } from './cities';
import {
  confirmFollow, followCopyFor, ownMessage, readFollowLink, readFollowPrefill, removeFollow, signUpFollow, validateFollow,
} from './follow';
import type { FollowCopy, FollowField, FollowInput, FollowMode, FollowResult } from './follow';
import './information/information.css';
import './contact/contact.css';
import './follow/follow.css';

type Link = { mode: FollowMode; token: string };
const cities = [...cityCatalog].sort((a, b) => a.name.localeCompare(b.name, 'fi'));

/** Follow tags and cities by e-mail: the signup form, and the page behind the links in the mails. */
export default function FollowScreen({ privacyUrl = '/privacy', submit = signUpFollow, locale = 'fi' }: {
  privacyUrl?: string; submit?: (input: FollowInput) => Promise<FollowResult>; locale?: string;
}) {
  const c = followCopyFor(locale);
  const [link, setLink] = useState<Link | null>(null);
  const [prefill, setPrefill] = useState({ city: '', tag: '' });
  const [sent, setSent] = useState(false);
  // Read after hydration so the server-rendered and first client render match.
  useEffect(() => {
    setLink(readFollowLink(window.location.search, window.location.hash));
    setPrefill(readFollowPrefill(window.location.search));
  }, []);
  return <article className="public-page-shell information-page contact-page" aria-labelledby="follow-title">
    <header className="public-page-header"><div className="public-page-header__content">
      <h1 className="public-page-header__title" id="follow-title">{link ? (link.mode === 'vahvista' ? c.confirmTitle : c.removeTitle) : c.title}</h1>
      {!link && !sent && <p className="public-page-header__description">{c.description}</p>}
    </div></header>
    <div className="public-content-stack">
      {link ? <LinkPanel link={link} c={c} /> : <FollowForm c={c} privacyUrl={privacyUrl} submit={submit} prefill={prefill} onSent={() => setSent(true)} />}
    </div>
  </article>;
}

function LinkPanel({ link, c }: { link: Link; c: FollowCopy }) {
  const [state, setState] = useState<'idle' | 'working' | 'done'>('idle');
  const [message, setMessage] = useState<{ error: boolean; text: string } | null>(null);
  const [dead, setDead] = useState(!link.token);
  const confirming = link.mode === 'vahvista';
  const status = useRef<HTMLParagraphElement>(null);
  const act = async () => {
    setState('working');
    const result = await (confirming ? confirmFollow : removeFollow)(link.token);
    if (result.ok) {
      setState('done');
      setMessage({ error: false, text: confirming ? c.confirmed : c.removed });
    } else {
      setState('idle');
      if (result.status === 410) setDead(true);
      // A failed removal never claims the address was already handled, and never shows the server's
      // "no need to do anything" text: the person must know mail may continue and what to do next.
      const text = !confirming
        ? (result.status === 410 || !link.token ? c.removeBad : c.error)
        : ownMessage(c, result, result.status === 410 || !link.token ? c.badLink : c.error);
      setMessage({ error: true, text });
    }
  };
  useEffect(() => { if (message) status.current?.focus(); }, [message]);
  return <section className="public-prose-card follow-link" aria-labelledby="follow-title">
    {state !== 'done' && !dead && <>
      <p>{confirming ? c.confirmIntro : c.removeIntro}</p>
      <div className="detail-actions">
        <button type="button" className="detail-button detail-button--primary" onClick={act} disabled={state === 'working' || !link.token}>
          {state === 'working' ? c.working : confirming ? c.confirmButton : c.removeButton}
        </button>
      </div>
    </>}
    {dead ? <div className="follow-alert" role="alert" ref={status as never} tabIndex={-1}>{message?.text ?? (confirming ? c.badLink : c.removeBad)}</div>
      : message && <p ref={status} tabIndex={-1} role="status" className={message.error ? 'follow-error' : undefined}>{message.text}</p>}
    {(state === 'done' || dead) && <div className="detail-actions follow-actions"><a className="detail-button" href="/">{c.home}</a></div>}
  </section>;
}

function FollowForm({ c, privacyUrl, submit, prefill, onSent }: {
  c: FollowCopy; onSent: () => void; privacyUrl: string; submit: (input: FollowInput) => Promise<FollowResult>; prefill: { city: string; tag: string };
}) {
  const [errors, setErrors] = useState<Partial<Record<FollowField, string>>>({});
  const [failure, setFailure] = useState('');
  const [sending, setSending] = useState(false);
  const [sentTo, setSentTo] = useState('');
  const count = Object.keys(errors).length;
  const done = useRef<HTMLDivElement>(null);
  useEffect(() => { if (sentTo) done.current?.focus(); }, [sentTo]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (sending) return;
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? '').trim();
    const input: FollowInput = {
      email: text('email'), city: text('city'), tag: text('tag'),
      frequency: text('frequency') === 'instant' ? 'instant' : 'weekly',
      consent: form.get('consent') === 'on', website: text('hp_trap'),
    };
    const found = validateFollow(input, c);
    setErrors(found);
    setFailure('');
    const first = (['target', 'email', 'consent'] as const).find(field => found[field]);
    if (first) {
      const name = first === 'target' ? 'city' : first;
      (event.currentTarget.elements.namedItem(name) as HTMLElement | null)?.focus();
      return;
    }
    setSending(true);
    const result = await submit(input);
    setSending(false);
    if (result.ok) { setSentTo(input.email); onSent(); }
    else setFailure(ownMessage(c, result, c.failed));
  }

  const invalid = (field: FollowField) => errors[field] ? { 'aria-invalid': true as const, 'aria-describedby': `follow-${field}-err` } : {};
  const fieldError = (field: FollowField) => errors[field] && <p className="follow-error" id={`follow-${field}-err`}>{errors[field]}</p>;

  if (sentTo) return <section className="public-prose-card" aria-labelledby="follow-done-title">
    <div ref={done} tabIndex={-1} role="status">
      <h2 id="follow-done-title">{c.doneTitle}</h2>
      <p>{c.doneSent} <strong>{sentTo}</strong>.</p>
      <p>{c.doneWait}</p>
    </div>
  </section>;

  return <section className="public-prose-card" aria-labelledby="follow-form-title">
    <h2 id="follow-form-title">{c.formTitle}</h2>
    <p>{c.intro}</p>
    <form className="contact-form follow-form" method="post" noValidate aria-busy={sending || undefined} onSubmit={onSubmit}>
      {(count > 0 || failure) && <div className="follow-alert" role="alert">
        {count > 0 ? <><strong>{c.errorTitle(count)}</strong></> : failure}
      </div>}
      <fieldset disabled={sending}>
        <div hidden aria-hidden="true">
          <label htmlFor="follow-hp">{c.honeypot}</label>
          <input type="text" id="follow-hp" name="hp_trap" tabIndex={-1} autoComplete="off" />
        </div>
        <label htmlFor="follow-city">{c.city}</label>
        <select id="follow-city" name="city" defaultValue={prefill.city} key={`city-${prefill.city}`} {...invalid('target')}>
          <option value="">{c.cityNone}</option>
          {cities.map(city => <option key={city.key} value={city.key}>{city.name}</option>)}
        </select>
        <label htmlFor="follow-tag">{c.tag}</label>
        <input type="text" id="follow-tag" name="tag" maxLength={40} autoComplete="off" placeholder={c.tagPlaceholder}
          defaultValue={prefill.tag} key={`tag-${prefill.tag}`} aria-describedby={`follow-tag-hint${errors.target ? ' follow-target-err' : ''}`}
          aria-invalid={errors.target ? true : undefined} />
        <p className="follow-hint" id="follow-tag-hint">{c.tagHint}</p>
        {fieldError('target')}
        <label htmlFor="follow-email">{c.email} <span aria-hidden="true">*</span></label>
        <input type="email" id="follow-email" name="email" autoComplete="email" inputMode="email" maxLength={254} required
          aria-describedby={`follow-email-hint${errors.email ? ' follow-email-err' : ''}`} aria-invalid={errors.email ? true : undefined} />
        <p className="follow-hint" id="follow-email-hint">{c.emailHint}</p>
        {fieldError('email')}
        <fieldset>
          <legend>{c.frequency}</legend>
          <label className="follow-choice"><input type="radio" name="frequency" value="weekly" defaultChecked />
            <span>{c.weekly}<small>{c.weeklyHint}</small></span></label>
          <label className="follow-choice"><input type="radio" name="frequency" value="instant" />
            <span>{c.instant}<small>{c.instantHint}</small></span></label>
        </fieldset>
        <label className="follow-choice"><input type="checkbox" name="consent" required {...invalid('consent')} />
          <span>{c.consent}</span></label>
        {fieldError('consent')}
        <p className="follow-hint">{c.privacyBefore}<a href={privacyUrl}>{c.privacyLink}</a>{c.privacyAfter}</p>
        <button type="submit" className="detail-button detail-button--primary">{sending ? c.sending : c.submit}</button>
      </fieldset>
    </form>
  </section>;
}
