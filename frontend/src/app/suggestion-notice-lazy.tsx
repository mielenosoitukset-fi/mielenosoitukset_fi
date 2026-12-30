import { useEffect, useState } from 'react';
import type { SuggestionNoticeBanner as Banner } from './suggestion-notice';

/**
 * The suggestion notice for pages that show it only after a redirect from the suggestion
 * forms (`?suggestion=<flag>`). The notice and its copy load only when the flag is in the
 * address, so the event and organization pages do not carry them in their initial script.
 * Like the notice itself, it renders nothing on the server and in the first client render.
 */
export function SuggestionNoticeBanner(props: { locale?: string }) {
  const [Notice, setNotice] = useState<typeof Banner | null>(null);
  useEffect(() => {
    if (!new URLSearchParams(window.location.search).has('suggestion')) return;
    let cancelled = false;
    void import('./suggestion-notice').then((module) => {
      if (!cancelled) setNotice(() => module.SuggestionNoticeBanner);
    }).catch((error) => console.error('Could not load the suggestion notice', error));
    return () => { cancelled = true; };
  }, []);
  return Notice ? <Notice {...props} /> : null;
}
