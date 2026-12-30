import { useEffect } from 'react';
import { PrideMap } from '../components/pride/PrideMap';
import { PrideCarrierLink } from './PrideCarrierLink';
import { PrideVolunteer } from './PrideVolunteer';
import { prideVolunteerCopyFor, prideVolunteerEnabled } from './pride-volunteer';
import { PublicListingPage } from '../pages/PublicListingPage';
import type { AppConfig, AppLocale } from './config';
import { copyFor } from './locale';
import { listingProps } from './listing';
import type { ListingBootstrap } from './listing';
import type { SessionSummary } from './session';

export const prideRoute = { name: 'listing', scope: 'tag', value: 'pride' } as const;

export const prideCopy = {
  title: 'Pride näkyväksi',
  lead: 'Löydä tulevat Pride-aiheiset mielenosoitukset eri puolilta Suomea ja ilmoita myös oma tapahtumasi.',
  empty: 'Meille ei ole vielä ilmoitettu tulevia Pride-mielenosoituksia.',
};

const prideCopyEn: typeof prideCopy = {
  title: 'Make Pride visible',
  lead: 'Find upcoming Pride demonstrations across Finland and add your own demonstration too.',
  empty: 'No upcoming Pride demonstrations have been submitted to us yet.',
};

export const prideCopyFor = (locale: AppLocale) => copyFor(locale, prideCopy, prideCopyEn);

const pageCopy = {
  aboutTitle: 'Miksi Pride näkyväksi?',
  about1: 'Pride näkyväksi kokoaa Pride-aiheiset mielenosoitukset yhteen paikkaan. Näkyvyys auttaa osallistujia löytämään tapahtumat ja tukee yhdenvertaisuutta.',
  about2: 'Jokaisella on oikeus olla oma itsensä ja osallistua ilman syrjintää.',
  guideTitle: 'Ilmoita Pride-mielenosoitus',
  step1a: 'Avaa ilmoituslomake', step1b: '. Kerro tapahtuman nimi, ajankohta, paikka ja kuvaus.',
  step2: 'Lisää tageihin pride, jotta tapahtuma löytyy tältä sivulta.',
  step3: 'Tarkista tiedot ja lähetä ilmoitus. Ylläpito käy ilmoitukset läpi ennen julkaisua.',
  rules: 'Ilmoitus ei saa sisältää syrjintää tai vihapuhetta. ', terms: 'Lue käyttöehdot',
  watch: 'Katso mielenosoitukset', submit: 'Ilmoita mielenosoitus',
  mapTitle: 'Pride-kartta',
  mapLead: 'Kartalla näkyvät kaikki tulevat Pride-mielenosoitukset. Listan haku ei rajaa karttaa.',
  listTitle: 'Pride-mielenosoitukset',
  noscript: 'Sivu toimii parhaiten, kun JavaScript on käytössä. Ilman sitä näet kevyemmän version.',
  all: 'Kaikki mielenosoitukset', cancelled: 'Peruttu',
};

const pageCopyEn: typeof pageCopy = {
  aboutTitle: 'Why make Pride visible?',
  about1: 'This page brings Pride demonstrations together in one place. Visibility helps participants find the demonstrations and supports equality.',
  about2: 'Everyone has the right to be themselves and to take part without discrimination.',
  guideTitle: 'Submit a Pride demonstration',
  step1a: 'Open the submission form', step1b: '. Give the name, time, place and description of the event.',
  step2: 'Add the tag “pride” so that the demonstration shows up on this page.',
  step3: 'Check the details and send the submission. The moderators review submissions before they are published.',
  rules: 'A submission must not contain discrimination or hate speech. ', terms: 'Read the terms of use',
  watch: 'See the demonstrations', submit: 'Submit a demonstration',
  mapTitle: 'Pride map',
  mapLead: 'The map shows all upcoming Pride demonstrations. Searching the list does not limit the map.',
  listTitle: 'Pride demonstrations',
  noscript: 'This page works best with JavaScript enabled. Without it you see a lighter version.',
  all: 'All demonstrations', cancelled: 'Cancelled',
};

export const pageCopyFor = (locale: AppLocale) => copyFor(locale, pageCopy, pageCopyEn);

const mapMessages = {
  title: 'Pride-kartta',
  loading: 'Ladataan Pride-karttaa…',
  error: 'Pride-kartan lataaminen epäonnistui. Yritä uudelleen.',
  retry: 'Yritä uudelleen',
  empty: 'Kartalla ei ole vielä tulevia Pride-mielenosoituksia.',
  noCoordinates: 'Tapahtumille ei ole karttasijaintia. Löydät ne mielenosoituslistasta.',
  tileError: 'Karttapohjan lataaminen epäonnistui. Tapahtumat löytyvät myös listasta.',
  popupDetails: 'Avaa mielenosoitus',
  summary: 'Pride-mielenosoituksia: __EVENTS__. Paikkakuntia: __CITIES__. Kartalla: __MAPPED__.',
  zoomIn: 'Lähennä', zoomOut: 'Loitonna',
  mapLabel: 'Pride-mielenosoitukset kartalla',
};

const mapMessagesEn: typeof mapMessages = {
  title: 'Pride map',
  loading: 'Loading the Pride map…',
  error: 'Loading the Pride map failed. Try again.',
  retry: 'Try again',
  empty: 'There are no upcoming Pride demonstrations on the map yet.',
  noCoordinates: 'These demonstrations have no map location. You can find them in the demonstration list.',
  tileError: 'Loading the map tiles failed. The demonstrations are also in the list.',
  popupDetails: 'Open demonstration',
  summary: 'Pride demonstrations: __EVENTS__. Cities: __CITIES__. On the map: __MAPPED__.',
  zoomIn: 'Zoom in', zoomOut: 'Zoom out',
  mapLabel: 'Pride demonstrations on the map',
};

/** Shared with the no-JavaScript document, so both keep the same background and instructions. */
export function PrideDetails({ submitUrl, locale = 'fi' }: { submitUrl: string; locale?: AppLocale }) {
  const t = pageCopyFor(locale);
  return <>
    <section className="pride-information" aria-labelledby="pride-about-title">
      <h2 id="pride-about-title">{t.aboutTitle}</h2>
      <p>{t.about1}</p>
      <p>{t.about2}</p>
    </section>

    <section className="pride-guidelines" id="demo-guidelines" aria-labelledby="pride-guidelines-title">
      <h2 id="pride-guidelines-title">{t.guideTitle}</h2>
      <ol>
        <li><a href={submitUrl}>{t.step1a}</a>{t.step1b}</li>
        <li>{t.step2}</li>
        <li>{t.step3}</li>
      </ol>
      <p>{t.rules}<a href="/terms">{t.terms}</a>.</p>
    </section>
  </>;
}

export default function PrideScreen({ config, session, listing }: {
  config: AppConfig; session: SessionSummary; listing?: ListingBootstrap;
}) {
  const props = listingProps(prideRoute, config, session);
  // The page mounts after the browser resolves the address hash, so a direct link has to scroll here.
  // Scrolling loads more events above the lower sections, so stay aligned until the reader takes over.
  useEffect(() => {
    const { hash } = window.location;
    const target = ['#demos', '#demo-guidelines', '#pride-map-section', '#banderolli'].includes(hash) ? document.querySelector(hash) : null;
    const page = document.querySelector('.pride-page');
    if (!target || !page) return undefined;
    const align = () => target.scrollIntoView({ block: 'start' });
    const observer = new ResizeObserver(align);
    observer.observe(page);
    const inputs = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
    const stop = () => {
      observer.disconnect();
      window.clearTimeout(timer);
      inputs.forEach(name => window.removeEventListener(name, stop));
    };
    const timer = window.setTimeout(stop, 8000);
    inputs.forEach(name => window.addEventListener(name, stop, { passive: true }));
    align();
    return stop;
  }, []);
  const volunteers = prideVolunteerEnabled();
  const prideCopy = prideCopyFor(config.locale);
  const t = pageCopyFor(config.locale);
  const volunteerCopy = prideVolunteerCopyFor(config.locale);
  return <div className="pride-page">
    <section className="pride-intro" aria-labelledby="pride-title">
      <h1 id="pride-title">{prideCopy.title}</h1>
      <p className="pride-intro__lead">{prideCopy.lead}</p>
      <div className="pride-actions">
        <a className="button button-primary" href="#demos">{t.watch}</a>
        <a className="button button-secondary" href={config.urls.submit}>{t.submit}</a>
        {volunteers && <a className="button button-secondary" href="#banderolli">{volunteerCopy.navButton}</a>}
      </div>
    </section>

    <PrideCarrierLink />

    <section className="pride-map-section" id="pride-map-section" aria-labelledby="pride-map-title">
      <header className="pride-section-header">
        <h2 id="pride-map-title">{t.mapTitle}</h2>
        <p>{t.mapLead}</p>
      </header>
      <PrideMap endpoint={props.endpoint} detailUrl={config.urls.detail} seriesUrl={config.urls.series}
        locale={config.locale} tag="pride" messages={config.locale === 'en' ? mapMessagesEn : mapMessages} />
    </section>

    <div id="demos">
      <PublicListingPage {...props} title={t.listTitle} headingLevel={2}
        messages={{ ...props.messages, empty: prideCopy.empty }}
        initialData={listing?.page ?? undefined} initialSearch={listing?.query}
        onSearch={search => {
          if (!session.siteAnalyticsEnabled || navigator.doNotTrack === '1') return;
          try { navigator.sendBeacon('/api/analytics/event', new Blob([
            JSON.stringify({ event: 'demo_search', resource_id: search.slice(0, 120) }),
          ], { type: 'application/json' })); } catch { /* Optional analytics. */ }
        }} />
    </div>

    {volunteers && <PrideVolunteer privacyUrl={config.urls.privacy} />}

    <PrideDetails submitUrl={config.urls.submit} locale={config.locale} />
  </div>;
}
