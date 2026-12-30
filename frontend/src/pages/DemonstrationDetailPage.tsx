import { Component, lazy, Suspense, useEffect, useMemo, useState, useSyncExternalStore, useTransition } from 'react';
import type { ReactNode } from 'react';
import { DetailActionDialog, Participation } from '../components/detail/DetailActions';
import type { DialogKind } from '../components/detail/DetailActions';
import { FollowButton } from '../components/detail/FollowButton';
import { DetailGallery } from '../components/detail/DetailGallery';
import { clockLabel, dateLabel, dateRangeLabel, safeHref, sanitizeDescription } from '../components/detail/content';
import { useDemonstration } from '../components/detail/useDemonstration';
import { useRelatedDemos } from '../components/detail/useRelatedDemos';
import type { DetailEvent, DetailProps } from '../components/detail/types';
import { isGeneratedPreview } from '../lib/event-image';
export type { DetailProps, DetailMessages } from '../components/detail/types';
const DetailMap = lazy(() => import('../components/detail/DetailMap'));

class MapBoundary extends Component<{ children: ReactNode; fallback: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? this.props.fallback : this.props.children; }
}
function Icon({ name }: { name: string }) { return <i className={`fa-solid fa-${name}`} aria-hidden="true" />; }
function LinkButton({ href, children, primary = false }: { href: string; children: ReactNode; primary?: boolean }) {
  const safe = safeHref(href);
  return safe ? <a className={`detail-button${primary ? ' detail-button--primary' : ''}`} href={safe}>{children}</a> : null;
}
const subscribeNever = () => () => undefined;
/**
 * The API's description_html is the same string on the server and in the
 * browser. Without it (an older payload) the browser sanitizes the description
 * itself, but only after hydration: the server cannot, and React never fixes
 * server markup inside dangerouslySetInnerHTML.
 */
function EventDescription({ event, label, empty }: { event: DetailEvent; label: string; empty: string }) {
  const browser = useSyncExternalStore(subscribeNever, () => true, () => false);
  const given = typeof event.description_html === 'string' ? event.description_html : null;
  const html = useMemo(() => given ?? (browser ? sanitizeDescription(event.description) : ''), [given, browser, event.description]);
  const pending = given === null && !browser && event.description.trim() !== '';
  return <section className="detail-section"><h2>{label}</h2>
    {html || pending ? <div className="detail-prose" dangerouslySetInnerHTML={{ __html: html }} /> : <p className="detail-note">{empty}</p>}
  </section>;
}

/**
 * Helsinki wall clock on a UTC basis, so two wall clocks can be subtracted.
 * The page has no timezone dependency of its own and the site is Helsinki-only.
 */
function helsinkiWallClock(now: number): number {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/Helsinki', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  }).formatToParts(new Date(now));
  const value = (type: string) => Number(parts.find((part) => part.type === type)?.value ?? 0);
  return Date.UTC(value('year'), value('month') - 1, value('day'), value('hour'), value('minute'), value('second'));
}

/** Event start on the same wall-clock basis, or null without a usable date. */
function startWallClock(date: string | null, time: string | null): number | null {
  if (!date || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null;
  const [year, month, day] = date.split('-').map(Number);
  const clock = /^(\d{1,2}):(\d{2})/.exec(time ?? '');
  const stamp = Date.UTC(year, month - 1, day, Number(clock?.[1] ?? 0), Number(clock?.[2] ?? 0));
  return Number.isFinite(stamp) ? stamp : null;
}

/**
 * Time left before the event starts, the legacy countdown card. Unit words come
 * from Intl, so no unit copy enters the catalog. Both sides are Helsinki wall
 * clocks; a daylight-saving switch inside the remaining window is the one case
 * this does not correct for.
 */
function Countdown({ event, label, locale, renderedAt }: { event: DetailEvent; label: string; locale: string; renderedAt?: number }) {
  const start = useMemo(() => startWallClock(event.date, event.start_time), [event.date, event.start_time]);
  // A server-rendered page starts from the server's clock so hydration sees the same text.
  const [now, setNow] = useState(() => renderedAt ?? Date.now());
  useEffect(() => {
    if (start === null) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, [start]);
  if (start === null) return null;
  const remaining = start - helsinkiWallClock(now);
  if (remaining <= 0) return null;
  const minutes = Math.max(1, Math.round(remaining / 60_000));
  const days = Math.floor(minutes / 1_440);
  const hours = Math.floor((minutes % 1_440) / 60);
  // A duration, not a relative date: "5 päivää 15 tuntia" reads correctly under
  // "Aikaa mielenosoituksen alkuun", where RelativeTimeFormat produced the
  // doubled "5 päivän päästä 15 tunnin päästä".
  const unit = (value: number, name: 'day' | 'hour' | 'minute') =>
    new Intl.NumberFormat(locale, { style: 'unit', unit: name, unitDisplay: 'long' }).format(value);
  const parts = days > 0 ? [unit(days, 'day'), unit(hours, 'hour')]
    : hours > 0 ? [unit(hours, 'hour'), unit(minutes % 60, 'minute')]
      : [unit(minutes, 'minute')];
  // Unit words come from the engine's Intl data, which may differ by a letter between the server and a browser.
  return <section className="detail-countdown"><h2>{label}</h2><p suppressHydrationWarning>{parts.join(' ')}</p></section>;
}
function ShareActions({ url, title, messages }: { url: string; title: string; messages: DetailProps['messages'] }) {
  const [shareCopied, setCopied] = useState<'idle' | 'success' | 'error'>('idle');
  async function copy() {
    try { await navigator.clipboard.writeText(url); setCopied('success'); } catch { setCopied('error'); }
  }
  return <div className="detail-share"><button className="detail-button detail-button--quiet" type="button" onClick={() => void copy()}><Icon name="link" />{messages.copyLink}</button>
    <a className="detail-button detail-button--quiet" target="_blank" rel="noopener noreferrer" href={`https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(url)}`}><i className="fa-brands fa-facebook-f" aria-hidden="true" />{messages.shareFacebook}</a>
    <a className="detail-button detail-button--quiet" target="_blank" rel="noopener noreferrer" href={`https://mastodon.social/share?text=${encodeURIComponent(`${title} ${url}`)}`}><i className="fa-brands fa-mastodon" aria-hidden="true" />{messages.shareMastodon}</a>
    <a className="detail-button detail-button--quiet" target="_blank" rel="noopener noreferrer" href={`https://twitter.com/intent/tweet?url=${encodeURIComponent(url)}&text=${encodeURIComponent(title)}`}><i className="fa-brands fa-x-twitter" aria-hidden="true" />{messages.shareX}</a>
    <a className="detail-button detail-button--quiet" target="_blank" rel="noopener noreferrer" href={`https://www.linkedin.com/shareArticle?mini=true&url=${encodeURIComponent(url)}&title=${encodeURIComponent(title)}`}><i className="fa-brands fa-linkedin-in" aria-hidden="true" />{messages.shareLinkedIn}</a>
    <span role="status">{shareCopied === 'success' ? messages.shareCopied : shareCopied === 'error' ? messages.copyFailed : ''}</span>
  </div>;
}
/** Address with the city appended, unless the address already names it ("00100 Helsinki"). */
export function placeLabel(address: string | null | undefined, city: string | null | undefined): string {
  const street = (address ?? '').trim();
  const town = (city ?? '').trim();
  if (!town) return street;
  if (!street) return town;
  const escaped = town.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`(^|[\\s,])${escaped}$`, 'iu').test(street) ? street : `${street}, ${town}`;
}

function EventContent({ event, props }: { event: DetailEvent; props: DetailProps }) {
  const text = props.messages;
  const [mapVisible, showMap] = useState(false);
  const [dialog, setDialog] = useState<DialogKind | null>(null);
  useEffect(() => { if (props.initialAction === 'invite') { setDialog('invite'); props.onIntentConsumed?.(); } }, [props.initialAction, props.onIntentConsumed]);
  const time = [clockLabel(event.start_time, props.locale), clockLabel(event.end_time, props.locale)].filter(Boolean).join('–');
  const location = placeLabel(event.address, event.city);
  const source = (event.cover_source ?? '').toLowerCase();
  const manualCover = !['auto', 'automatic'].includes(source) && !isGeneratedPreview(event.cover_picture)
    && (source || event.cover_picture !== event.preview_image) ? event.cover_picture : null;
  const images = event.gallery_images.length ? event.gallery_images : [event.img || manualCover].filter((value): value is string => Boolean(value));
  const externalEvent = safeHref(event.facebook);
  const directions = event.latitude !== null && event.longitude !== null
    ? `https://www.openstreetmap.org/?mlat=${event.latitude}&mlon=${event.longitude}#map=17/${event.latitude}/${event.longitude}`
    : `https://www.openstreetmap.org/search?query=${encodeURIComponent(location)}`;
  return <>
    <header className="detail-heading">
      {event.cancelled && <p className="detail-cancelled" role="status"><Icon name="ban" />{text.cancelled}</p>}
      <h1>{event.title}</h1>
      <dl className="detail-facts"><div><dt><Icon name="calendar-days" />{text.date}</dt><dd suppressHydrationWarning>{dateRangeLabel(event.date, event.end_date, props.locale)}<span>{time ? <>{time}{event.start_time && !event.end_time ? ` ${text.startingFrom}` : ''}</> : text.unknownTime}</span></dd></div>
        {location && <div><dt><Icon name="location-dot" />{text.location}</dt><dd>{location}</dd></div>}</dl>
      <div className="detail-actions">
        {!event.cancelled && <><button type="button" className="detail-button detail-button--primary" onClick={() => setDialog('reminder')}><Icon name="bell" />{text.reminder}</button>
          <LinkButton href={props.urls.calendar}><Icon name="calendar-plus" />{text.calendar}</LinkButton></>}
        <button type="button" className="detail-button" onClick={() => setDialog('report')}><Icon name="flag" />{text.report}</button>
      </div>
      {props.authenticated && props.recurringTargetId && !event.cancelled && <FollowButton props={props} />}
    </header>
    <RelatedDemonstrations props={props} id={event._id} />
    <SeriesNavigation props={props} />
    {!event.cancelled && <Countdown event={event} label={text.countdown} locale={props.locale} renderedAt={props.renderedAt} />}
    <div className="detail-layout"><div className="detail-main">
      <DetailGallery key={event._id} images={images} title={event.title} messages={text} />
      <EventDescription event={event} label={text.description} empty={text.noDescription} />
      {event.route.length > 0 && <section className="detail-section"><h2>{text.route}</h2><ol className="detail-route">{event.route.map((stop, index) => <li key={`${index}-${stop}`}>{stop}</li>)}</ol></section>}
      <section className="detail-section"><h2>{text.organizers}</h2>{event.organizers.some((organizer) => organizer.organization_id && !organizer.is_private) && <p className="detail-note" role="note"><Icon name="circle-info" />{text.followDisabled}</p>}      {event.organizers.length ? <ul className="detail-organizers">{event.organizers.map((organizer, index) => <li key={`${index}-${organizer.name}`}>
        {safeHref(organizer.logo) && <img className="detail-organizer__logo" src={safeHref(organizer.logo)} alt="" width={48} height={48} loading="lazy" decoding="async" />}
        <h3>{organizer.name || text.anonymousOrganizer}</h3><div>{organizer.organization_id && !organizer.is_private && <a href={safeHref(`${props.urls.organizationPrefix}${encodeURIComponent(organizer.organization_id)}`)}>{text.organizerProfile}</a>}{props.authenticated && organizer.organization_id && (props.followableOrganizations ?? []).includes(organizer.organization_id) && <FollowButton props={props} organizationId={organizer.organization_id} disabled />}
        {safeHref(organizer.website) && <a href={safeHref(organizer.website)} target="_blank" rel="noopener noreferrer">{text.website}<Icon name="arrow-up-right-from-square" /></a>}
        {organizer.email && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(organizer.email) && <a className="detail-organizer__mail" href={`mailto:${encodeURIComponent(organizer.email)}`} aria-label={`${text.sendEmail}: ${organizer.name || text.anonymousOrganizer}, ${organizer.email}`}><Icon name="envelope" /><span>{text.sendEmail}</span><span className="detail-organizer__address">{organizer.email}</span></a>}</div>
      </li>)}</ul> : <p className="detail-note">{text.noOrganizers}</p>}</section>
      {event.tags.length > 0 && <div className="detail-tags">{event.tags.map(tag => <a key={tag} href={safeHref(`${props.urls.tagPrefix}${encodeURIComponent(tag)}`)}>#{tag}</a>)}</div>}
      {externalEvent && <LinkButton href={externalEvent}>{text.facebook}</LinkButton>}
    </div><div className="detail-aside">
      <section className="detail-section detail-location"><h2>{text.location}</h2><p>{location}</p><a href={directions} target="_blank" rel="noopener noreferrer">{text.directions}<Icon name="arrow-up-right-from-square" /></a>
        {((event.latitude !== null && event.longitude !== null) || location) && (mapVisible
          ? <MapBoundary fallback={<p>{text.mapError ?? text.error}</p>}><Suspense fallback={<div className="detail-map" role="status">{text.mapLoading}</div>}><DetailMap key={event._id} latitude={event.latitude} longitude={event.longitude} query={location} messages={text} /></Suspense></MapBoundary>
          : <button className="detail-button" type="button" onClick={() => showMap(true)}><Icon name="map" />{text.showMap}</button>)}
      </section>
      {event.cancelled
        ? <section className="detail-section"><h2>{text.attend}</h2>
            <p className="detail-note" role="note"><Icon name="ban" />{text.participationClosed}</p>
          </section>
        : <section className="detail-section"><h2>{text.attend}</h2><Participation event={event} props={props} />
            {event.likes !== null && <p className="detail-attendees"><Icon name="users" />{event.likes} {event.likes === 1 ? text.participantsSingular ?? text.participants : text.participants}</p>}
            <button type="button" className="detail-button" onClick={() => setDialog('invite')}>{text.invite}</button>
          </section>}
      <section className="detail-section"><h2>{text.share}</h2><ShareActions url={props.canonicalUrl} title={event.title} messages={text} /></section>
    </div></div>
    {dialog && <DetailActionDialog key={dialog} kind={dialog} event={event} props={props} close={() => setDialog(null)} />}
  </>;
}

function RelatedDemonstrations({ props, id }: { props: DetailProps; id: string }) {
  const rows = useRelatedDemos(props.endpoint, id, props.locale, !props.preview,
    props.initialEvent && props.initialRelated ? { id: props.initialEvent._id, rows: props.initialRelated } : undefined);
  if (rows.length === 0) return null;
  return <nav className="detail-related" aria-label={props.messages.relatedTo}>
    <strong>{props.messages.relatedTo}</strong>
    <ul>{rows.map(row => {
      // An occurrence of a public series links to its series page directly,
      // which the occurrence path would only redirect to.
      const href = safeHref(row.detail_url ?? `${props.urls.detailPrefix}${encodeURIComponent(row.slug || row.id)}`);
      const meta = [dateLabel(row.date ?? null, props.locale), row.city].filter(Boolean).join(', ');
      return <li key={row.id}>{href ? <a href={href} className={row.cancelled ? 'is-cancelled' : ''}>{row.title}</a> : row.title}
        {meta && <small suppressHydrationWarning>{meta}</small>}{row.cancelled && <small>{props.messages.cancelled}</small>}</li>;
    })}</ul>
  </nav>;
}

function SeriesNavigation({ props }: { props: DetailProps }) {
  const [pending, startTransition] = useTransition();
  const text = props.messages;
  if (!props.series) return null;
  const all = props.series.occurrences;
  const next = all.find(item => !item.past && !item.cancelled);
  const others = all.filter(item => item !== next);
  const upcoming = others.filter(item => !item.past);
  const past = others.filter(item => item.past);
  const link = (item: typeof all[number]) => <a key={item.id}
    href={safeHref(item.url)} aria-current={item.id === props.id ? 'page' : undefined} className={item.cancelled ? 'is-cancelled' : ''}
    onClick={e => { if (!props.onSelect || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return; e.preventDefault(); startTransition(() => props.onSelect?.(item.id, item.url)); }}>
    <span suppressHydrationWarning>{dateLabel(item.date, props.locale)}</span><small>{item.cancelled ? text.cancelled : clockLabel(item.start_time ?? null, props.locale)}</small>
  </a>;
  return <nav className="detail-series" aria-label={props.series.title} aria-busy={pending}>
    {next && <p className="detail-series__next"><strong>{text.nextOccurrence}</strong>{link(next)}</p>}
    {others.length > 0 && <details className="detail-series__more">
      <summary>{text.otherDates} ({others.length})</summary>
      {upcoming.length > 0 && <div className="detail-series__items">{upcoming.map(link)}</div>}
      {past.length > 0 && <details className="detail-series__past">
        <summary>{text.pastDates} ({past.length})</summary>
        <div className="detail-series__items">{past.map(link)}</div>
      </details>}
    </details>}
  </nav>;
}

/** Portable screen: host supplies routes, translations and navigation adapter. */
export function DemonstrationDetailPage(props: DetailProps) {
  const { state, retry } = useDemonstration(props.endpoint, props.id, props.locale, props.preview?.event, props.initialEvent);
  useEffect(() => { if (state.status === 'ready') props.onLoaded?.(state.event); }, [state, props.onLoaded]);
  let content: ReactNode;
  if (state.status === 'loading') content = <div className="detail-loading" role="status" aria-busy="true"><span className="detail-loading__bar" />{props.messages.loading}</div>;
  else if (state.status === 'error' || state.status === 'not-found') content = <section className="detail-error" role="alert"><h1>{state.status === 'not-found' ? props.messages.notFound : props.messages.error}</h1><div className="detail-actions">
    {state.status === 'error' && <button type="button" className="detail-button detail-button--primary" onClick={retry}>{props.messages.retry}</button>}
    <LinkButton href={props.urls.listing}>{props.messages.allEvents}</LinkButton>
  </div></section>;
  else content = <EventContent key={state.event._id} event={state.event} props={props} />;
  return <article className="public-detail" aria-busy={state.status === 'loading'}>{content}</article>;
}
