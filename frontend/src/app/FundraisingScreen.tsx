import data from '../../../mielenosoitukset_fi/utils/data/fundraising.json';
import qrcode from 'qrcode-generator';
import type { AppConfig } from './config';
import { fundraisingCopyFor } from './fundraising-copy';
import type { AppLocale } from './config';
import { ReminderLinkPanel } from './FundraisingReminder';
import { useEffect, useState } from 'react';
import { activeMobilepayUrl, contactParts, fundraisingDetails, fundraisingExtras } from './fundraising';
import type { FundraisingDetails, FundraisingExtras } from './fundraising';

const finnishDate = (iso: string) => iso.split('-').reverse().map(part => String(Number(part))).join('.');
const monthsEn = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
/** 13 March 2027 in English, 13.3.2027 in Finnish. */
const dateText = (iso: string, locale: AppLocale) => {
  const [year, month, day] = iso.split('-').map(Number);
  return locale === 'en' && monthsEn[month - 1] ? `${day} ${monthsEn[month - 1]} ${year}` : finnishDate(iso);
};

const text = {
  fi: {
    qrLabel: 'QR-koodi MobilePay-lahjoitukseen', scan: 'Skannaa puhelimella', copied: 'Kopioitu', copy: 'Kopioi',
    copyFailed: 'Kopiointi ei onnistunut. Valitse teksti ja kopioi se itse.', linkCopied: 'Linkki kopioitu', sharePage: 'Jaa sivu',
    donateMobilepay: 'Lahjoita MobilePaylla', donate: 'Lahjoita',
    opens: 'Aukeaa', preparation: 'Valmistelussa', open: 'Keräys avoinna', closed: 'Lahjoittaminen suljettu', later: 'Vahvistetaan myöhemmin',
    title: 'Auta mielen\u00adosoituksia löytymään', howTitle: 'Näin lahjoitat', mobilepayNote: 'Valitse summa sovelluksessa. Lahjoitus on vapaaehtoinen.',
    transfer: 'Tilisiirto', recipient: 'Saaja', copyRecipient: 'Kopioi saajan nimi', recipientDone: 'Saajan nimi kopioitu',
    iban: 'Tilinumero (IBAN)', copyIban: 'Kopioi tilinumero', ibanDone: 'Tilinumero kopioitu', copyBic: 'Kopioi BIC', bicDone: 'BIC kopioitu',
    reference: 'Viite', copyReference: 'Kopioi viite', referenceDone: 'Viite kopioitu', message: 'Viesti', messageValue: 'Pienkeräys',
    copyMessage: 'Kopioi viesti', messageDone: 'Viesti kopioitu', messageNote: 'Viesti auttaa tunnistamaan lahjoituksen, mutta sitä ei vaadita.',
    goDonate: 'Siirry lahjoittamaan', deadlineBefore: 'Lahjoita vain keräysaikana ',
    opensOn: (date: string) => `Pienkeräys aukeaa ${date}`, notOpenYet: 'Lahjoittaminen ei ole vielä avoinna', isClosed: 'Lahjoittaminen on suljettu',
    preText: 'Tilinumero ja lahjoitusohjeet julkaistaan tällä sivulla, kun keräys alkaa. Lahjoita vasta, kun keräysaika on alkanut.',
    onlyDuring: 'Lahjoittaa voi vain vahvistettuna keräysaikana, kun keräys on avoinna.', whenConfirmed: 'Lahjoitusohjeet julkaistaan, kun tiedot on vahvistettu.',
    sections: 'Sivun osiot', whereMoney: 'Mihin raha menee', details: 'Keräyksen tiedot', askMore: 'Kysy lisää', share: 'Jaa sivu',
    number: 'Pienkeräysnumero', period: 'Keräysaika', area: 'Keräysalue', status: 'Tilanne',
    whatIs: 'Mikä on Mielenosoitukset.fi?',
    whatIs1: 'Mielenosoitukset.fi kokoaa Suomessa järjestettäviä mielenosoituksia yhteen paikkaan. Palvelusta voit etsiä tulevia tapahtumia ja ilmoittaa mielenosoituksesta muiden löydettäväksi.',
    whatIs2: 'Palvelu on riippumaton, voittoa tavoittelematon vapaaehtoisprojekti. Tavoitteena on helpottaa tapahtumien löytämistä ja osallistumista.',
    readMore: 'Lue lisää palvelusta',
    q1: 'Voinko lahjoittaa keräysajan jälkeen?', a1: 'Et voi. Lahjoita vain keräysaikana. Keräysajan päätyttyä lahjoitusohjeet poistuvat tältä sivulta.',
    q2: 'Mitä jos varoja jää yli?',
    organisers: 'Keräyksen järjestäjät', organiserContact: 'Järjestäjien yhteystiedot',
    contactBefore: 'Onko sinulla kysyttävää keräyksestä? Kirjoita osoitteeseen ', contactMid: ' tai käytä ', contactLink: 'yhteydenottolomaketta', contactAfter: '.',
    shareLead: 'Kerro keräyksestä tutuillesi.', shareTitle: 'Pienkeräys – Mielenosoitukset.fi',
  },
  en: {
    qrLabel: 'QR code for a MobilePay donation', scan: 'Scan with your phone', copied: 'Copied', copy: 'Copy',
    copyFailed: 'Copying failed. Select the text and copy it yourself.', linkCopied: 'Link copied', sharePage: 'Share this page',
    donateMobilepay: 'Donate with MobilePay', donate: 'Donate',
    opens: 'Opens', preparation: 'In preparation', open: 'Fundraiser open', closed: 'Donating is closed', later: 'To be confirmed later',
    title: 'Help demonstrations get found', howTitle: 'How to donate', mobilepayNote: 'Choose the amount in the app. Donating is voluntary.',
    transfer: 'Bank transfer', recipient: 'Recipient', copyRecipient: 'Copy the recipient name', recipientDone: 'Recipient name copied',
    iban: 'Account number (IBAN)', copyIban: 'Copy the account number', ibanDone: 'Account number copied', copyBic: 'Copy BIC', bicDone: 'BIC copied',
    reference: 'Reference', copyReference: 'Copy the reference', referenceDone: 'Reference copied', message: 'Message', messageValue: 'Fundraiser',
    copyMessage: 'Copy the message', messageDone: 'Message copied', messageNote: 'The message helps identify the donation, but it is not required.',
    goDonate: 'Go to donate', deadlineBefore: 'Donate only during the fundraising period ',
    opensOn: (date: string) => `The fundraiser opens on ${date}`, notOpenYet: 'Donating is not open yet', isClosed: 'Donating is closed',
    preText: 'The account number and donation instructions will be published on this page when the fundraiser starts. Donate only after the fundraising period has begun.',
    onlyDuring: 'You can donate only during the confirmed fundraising period, while the fundraiser is open.', whenConfirmed: 'The donation instructions will be published once the details have been confirmed.',
    sections: 'Page sections', whereMoney: 'Where the money goes', details: 'Fundraiser details', askMore: 'Ask a question', share: 'Share this page',
    number: 'Small-scale fundraiser number', period: 'Fundraising period', area: 'Fundraising area', status: 'Status',
    whatIs: 'What is Mielenosoitukset.fi?',
    whatIs1: 'Mielenosoitukset.fi brings the demonstrations held in Finland together in one place. In the service you can look for upcoming demonstrations and submit a demonstration for others to find.',
    whatIs2: 'The service is an independent, non-profit volunteer project. The goal is to make it easier to find demonstrations and take part.',
    readMore: 'Read more about the service',
    q1: 'Can I donate after the fundraising period?', a1: 'No. Donate only during the fundraising period. After the period ends, the donation instructions are removed from this page.',
    q2: 'What if there are funds left over?',
    // Finnish fallback: a human translator writes the English later.
    organisers: 'Keräyksen järjestäjät', organiserContact: 'Järjestäjien yhteystiedot',
    contactBefore: 'Do you have questions about the fundraiser? Write to ', contactMid: ' or use the ', contactLink: 'contact form', contactAfter: '.',
    shareLead: 'Tell your friends about the fundraiser.', shareTitle: 'Small-scale fundraiser – Mielenosoitukset.fi',
  },
};
type Text = typeof text.fi;

function Arrow() {
  return <i className="fas fa-arrow-right" aria-hidden="true" />;
}

/** QR code for the active MobilePay link, drawn as one SVG path so it needs no script. */
function MobilepayQr({ url, t }: { url: string; t: Text }) {
  const qr = qrcode(0, 'M');
  qr.addData(url);
  qr.make();
  const size = qr.getModuleCount();
  let path = '';
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (qr.isDark(y, x)) path += `M${x} ${y}h1v1h-1z`;
  return <figure className="fundraising-qr">
    <svg viewBox={`-4 -4 ${size + 8} ${size + 8}`} role="img" aria-label={t.qrLabel} shapeRendering="crispEdges">
      <rect x="-4" y="-4" width={size + 8} height={size + 8} fill="#fff" />
      <path d={path} fill="#000" />
    </svg>
    <figcaption>{t.scan}</figcaption>
  </figure>;
}

/** One value with its own copy button; the button label and status name the field for assistive technology. */
function CopyField({ label, value, copyLabel, doneText, mono, t }: { label: string; value: string; copyLabel: string; doneText: string; mono?: boolean; t: Text }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setState('copied');
    } catch {
      setState('failed');
    }
    window.setTimeout(() => setState('idle'), 2500);
  };
  return <div className="fundraising-field">
    <dt>{label}</dt>
    <dd>
      <span className={mono ? 'fundraising-field__value fundraising-iban' : 'fundraising-field__value'}>{mono ? value.replace(/ (\S+)$/, '\u00a0$1') : value}</span>
      <button type="button" className="fundraising-copy" onClick={copy} aria-label={copyLabel}>{state === 'copied' ? t.copied : t.copy}</button>
      <span className="fundraising-copy__status" role="status">{state === 'copied' ? doneText : state === 'failed' ? t.copyFailed : ''}</span>
    </dd>
  </div>;
}

/** Native share sheet where the browser has one, otherwise a copied link. */
function ShareButton({ url, title, t }: { url: string; title: string; t: Text }) {
  const [done, setDone] = useState('');
  const share = async () => {
    try {
      if (typeof navigator.share === 'function') await navigator.share({ title, url });
      else {
        await navigator.clipboard.writeText(url);
        setDone(t.linkCopied);
      }
    } catch {
      // The visitor closed the share sheet, or the browser blocked copying: nothing to report.
    }
  };
  return <>
    <button type="button" className="fundraising-copy fundraising-copy--ghost" onClick={share}>{t.sharePage}</button>
    <span className="fundraising-copy__status" role="status">{done}</span>
  </>;
}

/** Mobile bar with the main donate action; shown only while the donate card is off screen. */
function StickyDonate({ href, external, t }: { href: string; external: boolean; t: Text }) {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const card = document.getElementById('lahjoita');
    if (!card || typeof IntersectionObserver === 'undefined') return;
    const watch = new IntersectionObserver(([entry]) => setVisible(!entry.isIntersecting && entry.boundingClientRect.top < 0));
    watch.observe(card);
    return () => watch.disconnect();
  }, []);
  return <div className="fundraising-sticky" data-visible={visible} aria-hidden={!visible}>
    <a className="fundraising-button" href={href} tabIndex={visible ? 0 : -1} {...(external ? { rel: 'noopener noreferrer' } : {})}>
      {external ? t.donateMobilepay : t.donate}
    </a>
  </div>;
}

/** The fundraising page: donating comes first, then purpose, trust facts and questions. */
export function FundraisingPage({ details, extras, config }: { details: FundraisingDetails; extras: FundraisingExtras; config: AppConfig }) {
  const f = details;
  const locale = config.locale;
  const t = text[locale === 'en' ? 'en' : 'fi'];
  const fundraisingCopy = fundraisingCopyFor(locale);
  const pre = extras.pre_launch;
  const opens = extras.opens_date;
  const mobilepayUrl = activeMobilepayUrl(f.mobilepay_links, extras.mobilepay_active);
  const open = !pre && f.can_donate;
  const status = pre ? `${t.opens} ${opens ? dateText(opens, locale) : ''}` : f.is_preparation ? t.preparation : f.can_donate ? t.open : t.closed;
  const period = f.display_start_date && f.display_end_date
    ? <><time dateTime={f.display_start_date}>{dateText(f.display_start_date, locale)}</time>–<time dateTime={f.display_end_date}>{dateText(f.display_end_date, locale)}</time></>
    : t.later;
  const pageUrl = `${config.origin}/ker%C3%A4ys`;
  return <article className="public-content campaign-page fundraising-page" lang={locale === 'en' ? 'en' : 'fi'}>
    <section className="campaign-fundraising-intro" aria-labelledby="fundraising-title">
      <h1 id="fundraising-title">{t.title}</h1>
      <p className="fundraising-lead">{fundraisingCopy.pageLead}</p>
    </section>

    <ReminderLinkPanel />

    {open ? <section className="public-content__card fundraising-donate" id="lahjoita" aria-labelledby="donate-title">
      <h2 id="donate-title">{t.howTitle}</h2>
      <div className="fundraising-donate__grid">
        {mobilepayUrl && <div className="fundraising-donate__mobilepay">
          <h3>MobilePay</h3>
          <a className="fundraising-button" href={mobilepayUrl} rel="noopener noreferrer">{t.donateMobilepay}</a>
          <p className="fundraising-note">{t.mobilepayNote}</p>
          <MobilepayQr url={mobilepayUrl} t={t} />
        </div>}
        {f.iban && <div className="fundraising-donate__bank">
          <h3>{t.transfer}</h3>
          <dl className="fundraising-fields">
            {f.recipient && <CopyField label={t.recipient} value={f.recipient} copyLabel={t.copyRecipient} doneText={t.recipientDone} t={t} />}
            <CopyField label={t.iban} value={f.iban} copyLabel={t.copyIban} doneText={t.ibanDone} mono t={t} />
            {extras.bic && <CopyField label="BIC" value={extras.bic} copyLabel={t.copyBic} doneText={t.bicDone} t={t} />}
            {f.reference
              ? <CopyField label={t.reference} value={f.reference} copyLabel={t.copyReference} doneText={t.referenceDone} t={t} />
              : <CopyField label={t.message} value={t.messageValue} copyLabel={t.copyMessage} doneText={t.messageDone} t={t} />}
          </dl>
          <p className="fundraising-note">{t.messageNote}</p>
        </div>}
      </div>
      {f.payment_url && <p><a className="public-content__link" href={f.payment_url} rel="noopener noreferrer">{t.goDonate} <Arrow /></a></p>}
      <p className="fundraising-deadline">{t.deadlineBefore}{dateText(f.start_date!, locale)}–{dateText(f.end_date!, locale)}.</p>
    </section> : <section className="public-content__card fundraising-donate" id="lahjoita" aria-labelledby="donate-title">
      <h2 id="donate-title">{pre && opens ? t.opensOn(dateText(opens, locale)) : f.is_preparation || pre ? t.notOpenYet : t.isClosed}</h2>
      <p>{pre ? t.preText : f.confirmed ? t.onlyDuring : t.whenConfirmed}</p>
    </section>}

    <nav aria-label={t.sections}><ul className="fundraising-chips">
      <li><a href="#miksi">{fundraisingCopy.whyTitle}</a></li>
      <li><a href="#kaytto">{t.whereMoney}</a></li>
      <li><a href="#keraus">{t.details}</a></li>
      <li><a href="#kysy">{t.askMore}</a></li>
      <li><a href="#jaa">{t.share}</a></li>
    </ul></nav>

    <section className="public-content__card" id="miksi" aria-labelledby="why-title">
      <h2 id="why-title">{fundraisingCopy.whyTitle}</h2>
      <ul className="fundraising-why">{fundraisingCopy.why.map(line => <li key={line}>{line}</li>)}</ul>
    </section>

    <section className="public-content__card" id="kaytto" aria-labelledby="purpose-title">
      <h2 id="purpose-title">{t.whereMoney}</h2>
      <p>{fundraisingCopy.purposeIntro} {fundraisingCopy.planIntro}</p>
      <div className="fundraising-tiles">
        <div><h3>{fundraisingCopy.stickersTitle}</h3><p>{fundraisingCopy.stickersLead}</p></div>
        <div><h3>{fundraisingCopy.bannersTitle}</h3><p>{fundraisingCopy.banners}</p></div>
        <div><h3>{fundraisingCopy.upkeepTitle}</h3><p>{fundraisingCopy.upkeep}</p></div>
      </div>
      <h3>{fundraisingCopy.secondaryTitle}</h3>
      <p>{fundraisingCopy.secondaryFriendly}</p>
      <details className="fundraising-official">
        <summary>{fundraisingCopy.officialTitle}</summary>
        <p>{fundraisingCopy.officialPrimary}</p>
        <p>{fundraisingCopy.officialSecondary}</p>
      </details>
    </section>

    <section className="public-content__card" id="keraus" aria-labelledby="summary-title">
      <h2 id="summary-title">{t.details}</h2>
      <dl className="fundraising-facts">
        <div><dt>{t.number}</dt><dd>{f.collection_number || t.later}</dd></div>
        <div><dt>{t.period}</dt><dd>{period}</dd></div>
        <div><dt>{t.area}</dt><dd>{config.locale === 'en' && extras.area === 'Koko Suomi Ahvenanmaata lukuun ottamatta' ? 'All of Finland except Åland' : extras.area || t.later}</dd></div>
        <div><dt>{t.status}</dt><dd>{status}</dd></div>
      </dl>
      <h3>{t.whatIs}</h3>
      <p>{t.whatIs1}</p>
      <p>{t.whatIs2}</p>
      <a className="public-content__link" href={config.urls.info}>{t.readMore} <Arrow /></a>
    </section>

    {(extras.organisers || extras.organiser_contact) && <section className="public-content__card fundraising-organisers" aria-labelledby="organisers-title">
      <h2 id="organisers-title">{t.organisers}</h2>
      {extras.organisers && <ul>{extras.organisers.split('\n').filter(Boolean).map((name, index) => <li key={index}>{name}</li>)}</ul>}
      {extras.organiser_contact && <p><strong>{t.organiserContact}:</strong> {contactParts(extras.organiser_contact).map((part, index) =>
        part.href ? <a key={index} className="public-content__link" href={part.href}>{part.text}</a> : part.text)}</p>}
    </section>}

    <section className="public-content__card" id="kysy" aria-labelledby="faq-title">
      <h2 id="faq-title">{t.askMore}</h2>
      <details className="fundraising-official"><summary>{t.q1}</summary>
        <p>{t.a1}</p></details>
      <details className="fundraising-official"><summary>{t.q2}</summary>
        <p>{fundraisingCopy.secondaryFriendly}</p></details>
      <p className="fundraising-contact">{t.contactBefore}<a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>{t.contactMid}<a href={config.urls.contact}>{t.contactLink}</a>{t.contactAfter}</p>
    </section>

    <section className="public-content__card" id="jaa" aria-labelledby="share-title">
      <h2 id="share-title">{t.sharePage}</h2>
      <p>{t.shareLead}</p>
      <ShareButton url={pageUrl} title={t.shareTitle} t={t} />
    </section>

    {open && (mobilepayUrl || f.iban) && <StickyDonate href={mobilepayUrl || '#lahjoita'} external={!!mobilepayUrl} t={t} />}
  </article>;
}

export const fundraisingData: unknown = data;

/** `data` is the API copy; the bundled file is the fallback when the API is unreachable. */
export default function FundraisingScreen({ config, today, data }: { config: AppConfig; today: string; data?: Record<string, unknown> | null }) {
  return <FundraisingPage details={fundraisingDetails(data ?? fundraisingData, today)} extras={fundraisingExtras(data ?? fundraisingData, today)} config={config} />;
}
