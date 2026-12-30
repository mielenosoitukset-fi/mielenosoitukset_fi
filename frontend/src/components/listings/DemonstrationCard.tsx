import { useEffect, useRef, useState } from 'react';
import { clockLabel } from '../../lib/clock-label';
import { formatIsoDate } from '../../app/format-date';
import type { Demonstration, Friend, ListingProps } from './types';
import { CARD_SIZES, cardVariants, imageCandidates } from '../../lib/event-image';

/** Server rendering has no location; the render entry supplies the public origin. */
function pageOrigin() {
  if (typeof window !== 'undefined') return window.location.origin;
  return (globalThis as { __MOSO_ORIGIN__?: string }).__MOSO_ORIGIN__ ?? '';
}
/**
 * The site's "today" is Helsinki's day, as in the API: the server renders the
 * badge by it, and a visitor's browser in another time zone hydrates the same.
 */
const helsinkiDate = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Helsinki' });
export function internalHref(value: string) {
  try {
    const url = new URL(value, pageOrigin());
    return url.origin === pageOrigin() ? `${url.pathname}${url.search}${url.hash}` : '#';
  } catch { return '#'; }
}
export function eventHref(event: Demonstration, props: Pick<ListingProps, 'seriesUrl' | 'detailUrl'>) {
  const fallback = event.parent ? props.seriesUrl.replace('__ID__', encodeURIComponent(event.parent))
    : props.detailUrl.replace('__ID__', encodeURIComponent(String(event.slug || event.running_number || event._id)));
  return internalHref(event.detail_url || fallback);
}
function inviteHref(href: string) {
  const url = new URL(href, pageOrigin());
  url.searchParams.set('action', 'inviteFriends');
  return `${url.pathname}${url.search}${url.hash}`;
}

export type CardProps = Pick<ListingProps, 'seriesUrl' | 'detailUrl' | 'tagUrl' | 'authenticated' | 'attendanceEndpoint' | 'locale'> & {
  messages: Pick<ListingProps['messages'], 'startingFrom' | 'endTime' | 'cancelled' | 'today' | 'loginPrompt' | 'loadingFriends' | 'attendingSuffix' | 'invite'>;
};

/** Card image that tries the next stored image when one fails and drops the
 * image area when none load, instead of showing a broken picture (#579).
 *
 * `priority` marks the list's first card, whose image is normally the page's
 * largest contentful paint. A lazy image is requested only after the
 * stylesheets have loaded and the page has been laid out; on a slow mobile
 * connection that wait, plus competing downloads at the default low priority,
 * delayed the first picture by several seconds (docs/performance/velocity/lcp-tail.md).
 *
 * `variants` are smaller copies of `variantsFor` (the card API's cover_image).
 * They replace that picture only; if a copy fails, the original is tried next,
 * then the remaining sources. `display: contents` keeps the img the flex item
 * the card styles size. */
/** Originals whose card copy failed in this page. A card mounted again, for
 * example after a filter, goes straight to the original instead of asking for
 * the failed copy once more. Only the browser adds to it (on an image error). */
const failedCopies = new Set<string>();

export function CardImage({ sources, alt, priority = false, variants, variantsFor }: {
  sources: string[]; alt: string; priority?: boolean; variants?: unknown; variantsFor?: string;
}) {
  const [index, setIndex] = useState(0);
  const [variantFailed, setVariantFailed] = useState(false);
  const image = useRef<HTMLImageElement>(null);
  const src = sources[index];
  const copies = !variantFailed && src !== undefined && src === variantsFor && !failedCopies.has(src)
    ? cardVariants(variants) : null;
  const fail = () => {
    if (copies) { failedCopies.add(src!); setVariantFailed(true); } else setIndex(current => current + 1);
  };
  useEffect(() => {
    // A server-rendered image may already have failed before hydration.
    const element = image.current;
    if (element && element.complete && element.naturalWidth === 0) fail();
  }, [src, copies?.src]);
  if (!src) return null;
  const loading = priority ? 'eager' : 'lazy';
  const fetchPriority = priority ? 'high' : undefined;
  if (copies) {
    return <div className="demo-card-image"><picture style={{ display: 'contents' }}>
      <source type="image/webp" srcSet={copies.srcSet} sizes={CARD_SIZES} />
      <img ref={image} src={copies.src} width={copies.width} height={copies.height} alt={alt}
        loading={loading} fetchPriority={fetchPriority} onError={fail} />
    </picture></div>;
  }
  return <div className="demo-card-image"><img ref={image} src={src} alt={alt}
    loading={loading} fetchPriority={fetchPriority} onError={fail} /></div>;
}

export function DemonstrationCard({ event, props, friends, priority = false }: {
  event: Demonstration; props: CardProps; friends: Friend[] | null; priority?: boolean;
}) {
  const text = props.messages;
  const tags = Array.isArray(event.tags) ? event.tags.filter(tag => typeof tag === 'string') : [];
  const pride = tags.some(tag => tag.toLowerCase() === 'pride');
  const covers = imageCandidates(event);
  const href = eventHref(event, props);
  const start = clockLabel(event.start_time_display, props.locale) || clockLabel(event.start_time, props.locale);
  const end = clockLabel(event.end_time_display, props.locale) || clockLabel(event.end_time, props.locale);
  const clock = start ? (end ? `${start}–${end}` : `${start} ${text.startingFrom}`)
    : end ? `${text.endTime}: ${end}` : '';
  const today = helsinkiDate.format(new Date());
  // The card is an article, not a link: its title link is the single keyboard stop, and the
  // date, place and cancelled badge stay readable. The click handler only widens the mouse target.
  return <article className={`grid-item demo-card${pride ? ' demo-card-pride' : ''}`}
    data-demo-id={event._id} data-href={href}
    onClick={event => {
      if (!(event.target as Element).closest('a, button')) window.location.assign(href);
    }}>
    <div className="demo-card-badges">
      {event.cancelled && <span className="demo-badge cancelled-badge">{text.cancelled}</span>}
      {event.date === today && <span className="demo-badge today-badge">{text.today}</span>}
      {pride && <span className="demo-badge pride-badge">Pride</span>}
    </div>
    {covers.length > 0 && <CardImage key={covers.join('\n')} sources={covers} alt={event.title || ''} priority={priority}
      variants={event.cover_variants} variantsFor={event.cover_image} />}
    <div className="demo-card-title"><a href={href}><span>{event.title}</span></a></div>
    <div className="demo-card-details">
      <div className="demo-card-date-time">
        <span className="demo-card-date"><i className="fa-regular fa-calendar" aria-hidden="true" /> {props.locale === 'en' && event.date ? formatIsoDate('en', event.date) : event.formatted_date || event.date_display || event.date}</span>
        {clock && <span className="demo-card-time"><i className="fa-regular fa-clock" aria-hidden="true" /> {clock}</span>}
      </div>
      <div className="demo-card-location-row">
        <span className="demo-card-city"><i className="fa-solid fa-city" aria-hidden="true" /> {event.city}</span>
        <span className="demo-card-address"><i className="fa-solid fa-location-dot" aria-hidden="true" /> {event.address}</span>
      </div>
      <div className="demo-card-tags">{tags.map(tag => <a key={tag} className="demo-card-tag"
        href={props.tagUrl.replace('__TAG__', encodeURIComponent(tag))}>#{tag}</a>)}</div>
    </div>
    {/* Signed-out visitors see no per-card login line: the header and footer already offer sign-in. */}
    {props.authenticated && <div className="demo-card-attending">
      {friends === null ? <div className="attending-loading"><span>{text.loadingFriends}</span></div>
        : friends.length ? <div className="demo-card-friends">{friends.slice(0, 3).map((friend, index) =>
          <img key={index} className="friend-avatar" src={friend.avatar} alt={friend.name} title={friend.name} />)}
          <span className="friends-text">{friends[0].name} {text.attendingSuffix}</span></div>
        : <a className="demo-card-no-friends" href={inviteHref(href)}><span className="plus-avatar">+</span><span className="invite-text">{text.invite}</span></a>}
    </div>}
  </article>;
}

/** One batch per mounted page. Eviction/unmount aborts only that page's request.
 * `priorityFirst` loads the first card's image eagerly at high priority; pass it
 * only for the batch at the top of the list, never for appended pages. */
export function DemonstrationCards({ events, props, priorityFirst = false }: {
  events: Demonstration[]; props: CardProps; priorityFirst?: boolean;
}) {
  const [friends, setFriends] = useState<Record<string, Friend[]> | null>(null);
  useEffect(() => {
    if (!props.authenticated || !events.length) return;
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(props.attendanceEndpoint, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
          body: JSON.stringify({ demo_ids: events.map(event => event._id) }), signal: controller.signal,
        });
        if (!response.ok) throw new Error('Attendance request failed');
        const data: unknown = await response.json();
        if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('Invalid attendance');
        const safe: Record<string, Friend[]> = {};
        for (const event of events) {
          const rows = (data as Record<string, unknown>)[event._id];
          safe[event._id] = Array.isArray(rows) ? rows.filter(row => row && typeof row.name === 'string'
            && (!row.avatar || typeof row.avatar === 'string')) : [];
        }
        if (!controller.signal.aborted) setFriends(safe);
      } catch {
        // Optional attendance never blocks navigation or leaves a permanent spinner.
        if (!controller.signal.aborted) setFriends({});
      }
    }
    void load();
    return () => controller.abort();
  }, [events, props]);
  return <>{events.map((event, index) => <DemonstrationCard key={event._id} event={event} props={props}
    friends={friends ? friends[event._id] || [] : null} priority={priorityFirst && index === 0} />)}</>;
}
