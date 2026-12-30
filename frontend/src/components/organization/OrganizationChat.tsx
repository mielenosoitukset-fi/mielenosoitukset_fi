import { useEffect, useRef, useState, type ComponentType } from 'react';
import { chatCopy } from './copy';
import './chat.css';

export function OrganizationChat({ authenticated, locale = 'fi' }: { authenticated: boolean; locale?: string }) {
  const copy = chatCopy(locale);
  const [open, setOpen] = useState(false);
  const [Panel, setPanel] = useState<ComponentType<{ onClose: () => void; locale?: string }> | null>(null);
  const [failed, setFailed] = useState(false);
  const launcher = useRef<HTMLButtonElement>(null);
  const load = () => { setFailed(false); void import('./ChatPanel').then(module => setPanel(() => module.default)).catch(() => setFailed(true)); };
  useEffect(() => {
    if (!open) return;
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') { setOpen(false); requestAnimationFrame(() => launcher.current?.focus()); } };
    document.addEventListener('keydown', escape);
    return () => document.removeEventListener('keydown', escape);
  }, [open]);
  if (!authenticated) return null;
  const close = () => { setOpen(false); requestAnimationFrame(() => launcher.current?.focus()); };
  return <div className="organization-chat">
    <button ref={launcher} id="chat-open-btn" type="button" hidden={open} aria-label={copy.open} aria-expanded={open} aria-controls="chat-widget" onClick={() => { setOpen(true); if (!Panel) load(); }}>💬</button>
    {open && (Panel ? <Panel onClose={close} locale={locale} /> : <section id="chat-widget" role="dialog" aria-label={copy.title}><header>{copy.title} <button type="button" autoFocus onClick={close} aria-label={copy.close}>✕</button></header>{failed ? <p role="alert">{copy.loadFailed} <button type="button" onClick={load}>{copy.retry}</button></p> : <p role="status">{copy.loadingMessages}</p>}</section>)}
  </div>;
}
