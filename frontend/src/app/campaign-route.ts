import type { AppConfig, AppLocale } from './config';
import type { CampaignPageProps } from '../pages/CampaignPage';
import { campaignSchedule } from './campaign-schedule';

export const campaignPath = '/kampanja/';

export const campaignCopy = {
  title: 'Yhdessä näkyväksi – Mielenosoitukset.fi',
  description: 'Tule tekemään Mielenosoitukset.fi-palvelua tunnetuksi. Voit auttaa omalla paikkakunnallasi tai verkossa.',
  image: '/static/kampanja/og-banner.png',
};

const campaignCopyEn: typeof campaignCopy = {
  title: 'Visible together – Mielenosoitukset.fi',
  description: 'Help make Mielenosoitukset.fi known. You can help in your own city or online.',
  image: '/static/kampanja/og-banner.png',
};

export const campaignCopyFor = (locale: AppLocale) => locale === 'en' ? campaignCopyEn : campaignCopy;

const volunteerMessagesEn = {
  required: 'Name and email address are required.',
  invalid: 'Check the highlighted details and try again.',
  success: 'Thank you for signing up. Check your email to confirm your sign-up.',
  failed: 'Signing up failed. Try again.',
  network: 'The connection to the service failed. Try again later.',
  sending: 'Sending…',
};

/**
 * Props for the campaign page; writes keep their Flask endpoints. `data` is the
 * shared fundraising configuration and `today` the Helsinki date, both chosen by
 * the server so the phase cannot differ between server and client.
 */
export function campaignProps(config: AppConfig, today: string, data?: unknown): CampaignPageProps {
  return {
    today,
    openingForm: Boolean(data && typeof data === 'object' && (data as { opening_interest_form?: unknown }).opening_interest_form === true),
    schedule: campaignSchedule(data),
    shareAddress: `${config.origin.replace(/^https?:\/\//, '')}${campaignPath.replace(/\/$/, '')}`,
    urls: { home: config.urls.home, fundraising: config.urls.fundraising, privacy: config.urls.privacy, pride: config.urls.pride },
    volunteer: {
      endpoint: '/kampanja/api/volunteers',
      messages: config.locale === 'en' ? volunteerMessagesEn : {
        required: 'Nimi ja sähköpostiosoite ovat pakollisia.',
        invalid: 'Tarkista korostetut tiedot ja yritä uudelleen.',
        success: 'Kiitos ilmoittautumisestasi. Tarkista sähköpostisi vahvistaaksesi ilmoittautumisen.',
        failed: 'Ilmoittautuminen epäonnistui. Yritä uudelleen.',
        network: 'Yhteys palveluun epäonnistui. Yritä myöhemmin uudelleen.',
        sending: 'Lähetetään…',
      },
    },
  };
}

/**
 * Whether the campaign is public. Mirrors Flask's gate: anything but an explicit
 * `published: true` from the API, including a failed read, is private.
 */
export async function loadCampaignPublication(readBase: string): Promise<boolean> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1500);
  try {
    const response = await fetch(`${readBase}/campaign/publication`, {
      signal: controller.signal, credentials: 'omit', headers: { Accept: 'application/json' },
    });
    if (!response.ok) return false;
    const data: unknown = await response.json();
    return Boolean(data && typeof data === 'object' && (data as { published?: unknown }).published === true);
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}
