import type { AppLocale } from './config';

export const contactPath = '/contact';

export const contactCopy = {
  title: 'Ota yhteyttä',
  description: 'Kysyttävää, ehdotuksia tai tarvitsetko apua? Ota yhteyttä ylläpitoon sähköpostilla tai lomakkeella.',
};

const contactCopyEn: typeof contactCopy = {
  title: 'Contact us',
  description: 'Questions, suggestions or need help? Contact the moderators by email or with the form.',
};

export const contactCopyFor = (locale: AppLocale) => locale === 'en' ? contactCopyEn : contactCopy;

export type ContactNotice = { category: 'success' | 'error' | 'warning'; message: string };

/**
 * The Go `POST /contact` cannot set Flask's flash cookie, so it redirects with
 * `?contact=<flag>`. Same texts as the Flask flashes; unknown flags show nothing.
 */
const contactNotices: Record<string, ContactNotice> = {
  sent: { category: 'success', message: 'Yhteydenottopyyntö välitetty onnistuneesti.' },
  invalid: { category: 'error', message: 'Tarkista lomakkeen tiedot ja yritä uudelleen.' },
  disabled: { category: 'warning', message: 'Yhteydenottolomake on tilapäisesti poissa käytöstä. Voit lähettää sähköpostia tukeen.' },
};

const contactNoticesEn: Record<string, ContactNotice> = {
  sent: { category: 'success', message: 'Your message was sent successfully.' },
  invalid: { category: 'error', message: 'Check the form details and try again.' },
  disabled: { category: 'warning', message: 'The contact form is temporarily unavailable. You can send an email to support.' },
};

export function contactNoticeFromSearch(search: string, locale: AppLocale = 'fi'): ContactNotice | null {
  const flag = new URLSearchParams(search).get('contact');
  const notices = locale === 'en' ? contactNoticesEn : contactNotices;
  return flag !== null && Object.hasOwn(notices, flag) ? notices[flag] : null;
}
