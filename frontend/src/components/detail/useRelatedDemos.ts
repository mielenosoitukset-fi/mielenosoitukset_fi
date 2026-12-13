import { useEffect, useRef, useState } from 'react';
import type { RelatedDemo } from './types';
import { safeHref } from './content';

export function parseRelated(value: unknown): RelatedDemo[] {
  const rows = value && typeof value === 'object' ? (value as { related?: unknown }).related : null;
  if (!Array.isArray(rows)) return [];
  const result: RelatedDemo[] = [];
  for (const raw of rows) {
    if (!raw || typeof raw !== 'object') continue;
    const row = raw as Record<string, unknown>;
    if (typeof row.id !== 'string' || !/^[a-f\d]{24}$/i.test(row.id) || typeof row.title !== 'string' || !row.title.trim()) continue;
    const text = (field: string) => (typeof row[field] === 'string' && row[field] ? row[field] as string : undefined);
    // Only a series page on this site is accepted as a link target.
    const detailUrl = text('detail_url');
    result.push({ id: row.id, title: row.title, slug: text('slug'), date: text('date'), start_time: text('start_time'),
      city: text('city'), cancelled: row.cancelled === true,
      ...(detailUrl && /^\/demonstration\/[a-f\d]{24}\/children\?occurrence=[A-Za-z0-9-]{1,200}$/.test(detailUrl) ? { detail_url: detailUrl } : {}) });
  }
  return result.slice(0, 10);
}

/**
 * Demonstrations an admin linked to this one ("Liittyy mielenosoitukseen").
 * The list is a courtesy: a failed or slow request shows nothing and never
 * blocks the page. Admin previews skip it, because the event may not be public.
 */
export function useRelatedDemos(endpoint: string, id: string, locale: string, enabled: boolean,
  initial?: { id: string; rows: RelatedDemo[] }): RelatedDemo[] {
  const key = `${endpoint}\n${id}\n${locale}`;
  // Rows the server already read for the first event are shown without a second request.
  const seeded = useRef(initial && initial.id === id ? key : '');
  const [stored, setStored] = useState<{ key: string; rows: RelatedDemo[] }>(() =>
    initial && initial.id === id ? { key, rows: initial.rows } : { key: '', rows: [] });
  useEffect(() => {
    const base = safeHref(endpoint);
    // The seed covers the first event only; coming back to it later reads it again.
    const fromServer = seeded.current === key;
    seeded.current = '';
    if (!enabled || !base || !/^[a-f\d]{24}$/i.test(id) || fromServer) return undefined;
    const controller = new AbortController();
    fetch(`${base.replace(/\/$/, '')}/${encodeURIComponent(id)}/related?lang=${encodeURIComponent(locale)}`, {
      signal: controller.signal, credentials: 'omit', headers: { Accept: 'application/json' },
    }).then(response => (response.ok ? response.json() : null))
      .then(data => { if (!controller.signal.aborted) setStored({ key, rows: parseRelated(data) }); })
      .catch(() => undefined);
    return () => controller.abort();
  }, [key, endpoint, id, locale, enabled]);
  return enabled && stored.key === key ? stored.rows : [];
}
