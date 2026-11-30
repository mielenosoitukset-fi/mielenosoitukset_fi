import { useEffect, useState } from 'react';
import { useLocale } from './locale';
import { suggestionCopyEn } from './suggest-change';

/**
 * Notice shown after the suggestion forms. The Go handlers cannot set Flask's
 * flash cookie, so they redirect with `?suggestion=<flag>` and this turns the
 * flag into the same message Flask flashes. Unknown flags show nothing.
 */
export type SuggestionNotice = { category: 'success' | 'error'; message: string };

const notices: Record<string, SuggestionNotice> = {
  saved: { category: 'success', message: 'Ehdotuksesi on tallennettu. Tarkistamme sen pian. Kiitos.' },
  sent: { category: 'success', message: 'Ehdotuksesi on vastaanotettu. Kiitos.' },
  cancelled: { category: 'success', message: 'Mielenosoitus on merkitty perutuksi.' },
  cancel_requested: { category: 'success', message: 'Peruutuspyyntö on lähetetty ylläpidolle.' },
  empty: { category: 'error', message: 'Muuta vähintään yhden kentän tietoja tai kirjoita kommentti ennen lähettämistä.' },
  failed: { category: 'error', message: 'Ehdotuksen tallentaminen epäonnistui. Yritä uudelleen.' },
  too_long: { category: 'error', message: 'Kuvaus on liian pitkä. Lyhennä sitä ja yritä uudelleen.' },
};

export function suggestionNoticeFromSearch(search: string, locale: string = 'fi'): SuggestionNotice | null {
  const flag = new URLSearchParams(search).get('suggestion');
  if (flag === null || !Object.hasOwn(notices, flag)) return null;
  return locale === 'en' ? { ...notices[flag], message: suggestionCopyEn.notices[flag] ?? notices[flag].message } : notices[flag];
}

/** Read after hydration so the server-rendered and first client render match. */
export function SuggestionNoticeBanner({ locale: given }: { locale?: string }) {
  // The organization and event pages pass nothing: use the page's own language.
  const page = useLocale();
  const locale = given ?? page;
  const [notice, setNotice] = useState<SuggestionNotice | null>(null);
  useEffect(() => setNotice(suggestionNoticeFromSearch(window.location.search, locale)), [locale]);
  if (!notice) return null;
  return <div className={`flash-message flash-message--inline suggestion-notice flash-${notice.category}`}
    role={notice.category === 'error' ? 'alert' : 'status'}><span className="flash-text">{notice.message}</span></div>;
}
