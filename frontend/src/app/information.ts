import type { AppLocale } from './config';

// The public content catalog is Finnish. Keep page metadata and route aliases
// with the standalone app, alongside the React components that use the copy.
export const informationPages = {
  info: {
    path: '/info', title: 'Tietoa Mielenosoitukset.fi-sivustosta',
    description: 'Olemme riippumaton, voittoa tavoittelematon alusta, joka yhdistää kaikki Suomen mielenosoitukset yhteen paikkaan. Edistämme vapaata mielipiteenilmaisua ja helpotamme osallistumista yhteiskunnallisiin tapahtumiin.',
  },
  guides: {
    path: '/ohjeet', title: 'Ohjeet järjestäjille',
    description: 'Selkeät ohjeet mielenosoituksen ilmoittamiseen, tapahtumakuviin ja organisaatiotileihin.',
  },
  privacy: {
    path: '/privacy', title: 'Tietosuojaseloste',
    description: 'Tässä selosteessa kerromme, mitä henkilötietoja Mielenosoitukset.fi-palvelu käsittelee, miksi tietoja käsitellään ja miten voit käyttää oikeuksiasi.',
  },
  terms: {
    path: '/terms', title: 'Käyttöehdot',
    description: 'Näissä ehdoissa kerrotaan Mielenosoitukset.fi-palvelun käytön periaatteista.',
  },
  translations: {
    path: '/upcoming/translations/', title: 'Käännöshanke',
    description: 'Mielenosoitukset.fi-sivustoa ollaan parhaillaan kääntämässä englanniksi ja ruotsiksi. Tavoitteena on, että koko sivusto ja sen perustoiminnot toimivat useilla kielillä, jotta mielenosoitukset olisivat saavutettavampia kaikille Suomessa.',
  },
} as const;

export type InformationPage = keyof typeof informationPages;

export function informationPageForPath(path: string): InformationPage | undefined {
  if (path === '/ohjeet/') return 'guides';
  return (Object.keys(informationPages) as InformationPage[]).find(key => informationPages[key].path === path);
}

export const informationPagesEn = {
  info: {
    title: 'About Mielenosoitukset.fi',
    description: 'We are an independent, non-profit platform that brings all demonstrations in Finland together in one place. We promote free expression and make it easier to take part in public events.',
  },
  guides: {
    title: 'Guides for organizers',
    description: 'Clear instructions for submitting a demonstration, event images and organization accounts.',
  },
  privacy: {
    title: 'Privacy notice',
    description: 'This notice explains what personal data Mielenosoitukset.fi processes, why it is processed and how you can exercise your rights.',
  },
  terms: {
    title: 'Terms of use',
    description: 'These terms set out the principles for using Mielenosoitukset.fi.',
  },
  translations: {
    title: 'Translation project',
    description: 'Mielenosoitukset.fi is being translated into English and Swedish. The goal is that the whole site and its basic functions work in several languages, so that demonstrations are more accessible to everyone in Finland.',
  },
} as const;

export const documentDatesEn = {
  privacy: { iso: '2026-11-26', label: '26 November 2026' },
  terms: { iso: '2026-12-01', label: '1 December 2026' },
};

export const informationUiEn = { updated: 'Updated' };


/** Title and description of an information page in the visitor's language. */
export function informationPageText(page: InformationPage, locale: AppLocale): { title: string; description: string } {
  return locale === 'en' ? informationPagesEn[page] : informationPages[page];
}
