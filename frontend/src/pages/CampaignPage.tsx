import { useState } from 'react';
import { OpeningLink } from '../components/OpeningLink';
import { OpeningInterestForm } from '../components/OpeningInterestForm';
import { VolunteerForm } from '../components/VolunteerForm';
import type { VolunteerFormProps } from '../components/VolunteerForm';
import { campaignPhase, defaultSchedule, enDate, enDayMonth, enRange, enWeekday, fiDate, fiDayMonth, fiRange, fiWeekdayEssive, fiWeekdayShort, fiWeekday } from '../app/campaign-schedule';
import { useLocale } from '../app/locale';
import type { AppLocale } from '../app/config';
import type { CampaignSchedule, Milestone } from '../app/campaign-schedule';

export interface CampaignPageProps {
  urls: { home: string; fundraising: string; privacy: string; pride?: string };
  volunteer: VolunteerFormProps;
  /** Dates from the shared fundraising configuration. */
  schedule?: CampaignSchedule;
  /** Helsinki date (`YYYY-MM-DD`) the server computed the phase from. */
  today: string;
  /** Address shown in the ready-made share text, without the scheme. */
  shareAddress?: string;
  /** The opening interest form is off until its backend ships. */
  openingForm?: boolean;
  serverFallback?: boolean;
}

const Icon = ({ name }: { name: string }) => <i className={`fa-solid fa-${name}`} aria-hidden="true" />;
const Arrow = () => <span aria-hidden="true">→</span>;

const areaEn = (area: string) => area === 'Koko Suomi Ahvenanmaata lukuun ottamatta' ? 'All of Finland except Åland' : area;

const dates = (locale: AppLocale) => locale === 'en'
  ? {
    date: enDate, dayMonth: enDayMonth, range: enRange, weekday: enWeekday,
    weekdayShort: (iso: string) => enWeekday(iso).slice(0, 3),
    openingLine: (iso: string) => `on ${enWeekday(iso)} ${enDate(iso)}`,
    cityIn: (schedule: CampaignSchedule) => `in ${schedule.openingCity}`,
    time: (value: string) => value.replace('.', ':'),
  }
  : {
    date: fiDate, dayMonth: fiDayMonth, range: fiRange, weekday: fiWeekday, weekdayShort: fiWeekdayShort,
    openingLine: (iso: string) => `${fiWeekdayEssive(iso)} ${fiDate(iso)}`,
    cityIn: (schedule: CampaignSchedule) => schedule.openingCityIn,
    time: (value: string) => value,
  };
type Dates = ReturnType<typeof dates>;

const text = {
  fi: {
    copyText: 'Kopioi teksti', textCopied: 'Teksti kopioitu', copyFailed: 'Kopiointi ei onnistunut. Valitse teksti ja kopioi se itse.',
    tlOpensTitle: 'Pienkeräys aukeaa', tlOpensText: 'Keräys rahoittaa kampanjan markkinointia ja palvelun ylläpitoa.', tlOpensLink: 'Tutustu pienkeräykseen',
    tlEndsTitle: 'Pienkeräys päättyy', tlEndsText: 'Keräysaika päättyy.',
    tlStartsTitle: 'Kampanja alkaa', tlStartsText: 'Kampanja käynnistyy eri puolilla Suomea.',
    tlOpeningTime: (weekday: string, date: string, time: string) => `${weekday} ${date}, klo ${time} alkaen`, tlOpeningTitle: 'Kampanjan avajaiset',
    tlOpeningText: (cityIn: string) => `${cityIn[0].toUpperCase()}${cityIn.slice(1)}. Paikka tarkentuu.`, tlOpeningLink: 'Ilmoittaudu kiinnostuneeksi',
    tlMarketingTitle: 'Markkinointiviikko', tlMarketingText: 'Kampanjan näkyvin viikko. Ohjelma tarkentuu.',
    tlHere: 'Tässä ollaan nyt', tlNext: 'Seuraavaksi',
    shareText: (date: string, address: string) => `Mielenosoitukset.fi kokoaa tulevat mielenosoitukset eri puolilta Suomea yhteen kalenteriin. Kampanja alkaa ${date}. Lue lisää: ${address}`,
    fundInfo: 'Tietoa keräyksestä', fundNumber: 'Pienkeräysnumero', fundTime: 'Aika', fundArea: 'Alue', fundPurpose: 'Käyttötarkoitus',
    fundPurposeText: 'Kampanjan markkinointi (tarrat, julisteet ja banderollit) sekä palvelun ylläpito', fundMore: 'Lue lisää keräyksestä',
    heroTitle: 'Mielenosoitukset.fi näkyviin kymmeniin kaupunkeihin',
    heroLead: 'Mielenosoitukset.fi kokoaa Suomen mielenosoitukset yhteen paikkaan. Kampanja tekee palvelun tunnetuksi, jotta yhä useampi löytää tiedon tulevista mielenosoituksista.',
    join: 'Tule mukaan', comeOpening: 'Tule avajaisiin', fundOpens: (when: string) => `Pienkeräys aukeaa ${when}`, donateTo: 'Lahjoita keräykseen',
    metaLine: (start: string, opening: string, city: string) => `Kampanja alkaa ${start}. Avajaiset ${opening} ${city}.`,
    factsTitle: 'Kampanja lyhyesti', factStickersNum: 'noin 25 000', factStickers: 'tarraa kampanjan tavoitteena', factBanners: 'banderollia, joista 8 Pride-banderollia', factWeek: 'markkinointiviikko',
    helpTitle: 'Näin voit auttaa', helpFundPre: 'Keräys rahoittaa kampanjan markkinointia ja palvelun ylläpitoa. Lahjoittaminen on mahdollista vasta, kun keräys avautuu.',
    subscribeReminder: 'Tilaa muistutus', helpFund: 'Keräys rahoittaa kampanjan markkinointia ja palvelun ylläpitoa.',
    volunteerTitle: 'Tule vapaaehtoiseksi', volunteerText: 'Jaa tarroja, kanna banderollia Pridessa tai auta viestinnässä.', signUp: 'Ilmoittaudu mukaan',
    openingCard: (opening: string, city: string) => `${opening[0].toUpperCase()}${opening.slice(1)} ${city}. Paikka tarkentuu.`, seeDetails: 'Katso tiedot',
    shareTitle: 'Jaa tieto eteenpäin', shareLead: 'Kopioi valmis teksti ja lähetä se ryhmään tai kaverille.', showText: 'Näytä teksti',
    whatTitle: 'Mistä on kyse', stickerAlt: 'Vuoden 2026 tarra: QR-koodi ja teksti Kaikki mielenosoitukset käden ulottuvilla', stickerCaption: 'Esimerkki: vuoden 2026 tarra',
    stickersTitle: 'Tarrat', stickersText: 'Tavoitteena on noin 25 000 tarraa kymmeniin kaupunkeihin. Tarroissa on palvelun osoite ja QR-koodi.',
    bannersTitle: 'Banderollit ja Pride näkyväksi', bannersText: 'Kampanjaan kuuluu 12 banderollia: 8 Pride-banderollia ja 4 tavallista. Tavoitteena on, että jokaisessa Pridessa on Mielenosoitukset.fi-banderolli. ', readMore: 'Lue lisää',
    upkeepTitle: 'Palvelun ylläpito', upkeepText: 'Kalenteri pysyy ajan tasalla ja kaikkien käytössä.', spread: 'Tule levittämään',
    scheduleTitle: 'Aikataulu',
    joinLead: (week: string) => `Yksikin ihminen riittää alkuun. Kerro, missä haluaisit auttaa, niin otamme yhteyttä. Jos haluat auttaa markkinointiviikolla ${week}, kerro siitä ilmoittautuessasi.`,
    volFormTitle: 'Ilmoittaudu vapaaehtoiseksi', volRequired: 'Nimi ja sähköposti ovat pakollisia.',
    volConfirm: 'Vahvistat ilmoittautumisen sähköpostilla. Käytämme tietoja vain yhteydenpitoon vapaaehtoistoiminnassa. ', privacy: 'Tietosuojaseloste',
    loadingForm: 'Lomaketta ladataan. Jos se ei avaudu, voit ottaa yhteyttä: ', noscript: 'Ilmoittautumislomake tarvitsee JavaScriptin. Tietojasi ei ole lähetetty.',
    openingTitle: (city: string) => `Kampanjan avajaiset ${city}`, day: 'Päivä', time: 'Aika', fromTime: (time: string) => `${time} alkaen`, place: 'Paikka', placeTbc: 'paikka tarkentuu',
    openingWelcome: 'Tervetuloa kampanjan avajaisiin. Tapaa vapaaehtoisia ja kuule, mitä kampanjassa tehdään. Ilmoittautuminen ei sido mihinkään.', formLoading: 'Lomaketta ladataan.',
    prideTitle: 'Pride näkyväksi', prideLead: 'Tavoitteena on, että jokaisessa Pridessa on Mielenosoitukset.fi-banderolli. Tarvitsemme kantajia. Banderolleja on 12: 8 Pride-banderollia ja 4 tavallista.',
    carrier: 'Ilmoittaudu kantajaksi', pairPride: 'Pride-banderollia', pairRegular: 'tavallista banderollia',
    faqTitle: 'Usein kysyttyä',
    q1: 'Milloin kampanja alkaa?', a1: (start: string, range: string) => `Kampanja alkaa ${start}. Sitä ennen keräämme pienkeräyksellä ${range} varoja tarroihin, banderolleihin ja palvelun ylläpitoon.`,
    q2: 'Mihin keräysvarat käytetään?', a2: 'Kampanjan markkinointiin eli tarroihin, julisteisiin ja banderolleihin sekä palvelun ylläpitoon. Tarkemmat tiedot ovat keräyssivulla.',
    q3: 'Onko keräys luvallinen?', a3: (number: string, range: string) => `Keräys on pienkeräys, jonka numero on ${number}. Keräysaika on ${range}, ja keräys on voimassa koko Suomessa Ahvenanmaata lukuun ottamatta.`,
    q4: 'Miten voin auttaa ilman rahaa?', a4: 'Voit ilmoittautua vapaaehtoiseksi, jakaa tietoa palvelusta tai tulla avajaisiin. Jakamiseen ei tarvita ilmoittautumista.',
    q5: 'Missä ja milloin avajaiset ovat?', a5: (opening: string, city: string, time: string) => `Kampanjan avajaiset ovat ${opening} ${city} kello ${time} alkaen. Paikka tarkentuu. Kerromme sen kaikille, jotka ovat ilmoittautuneet kiinnostuneiksi.`,
    q6: 'Mitä tietoja tallennamme, kun ilmoittaudut avajaisiin?', a6: 'Tallennamme sähköpostiosoitteesi ja halutessasi paikkakunnan sekä vastauksesi pääsylippukysymykseen. Käytämme tietoja vain avajaisia koskeviin viesteihin. Voit perua milloin tahansa. Poistamme tiedot avajaisten jälkeen, ellet anna uutta suostumusta.',
    q7: 'Mikä on markkinointiviikko?', a7: (week: string) => `Markkinointiviikko on ${week}, maanantaista sunnuntaihin. Tavoitteena on tehdä siitä kampanjan näkyvin viikko. Ohjelma tarkentuu myöhemmin.`,
    q8: 'Miten tarrat jaetaan?', a8: 'Voit ilmoittautua vapaaehtoiseksi ja kertoa, että voisit ottaa vastaan oman alueesi tarroja ja auttaa jakamaan niitä. Otamme sinuun yhteyttä myöhemmin. Toimituksesta tai aikataulusta emme lupaa vielä mitään.',
    closing: 'Mielenosoitukset.fi löytyy sieltä, minne tieto ehtii. Auta viemään se perille.',
  },
  en: {
    copyText: 'Copy text', textCopied: 'Text copied', copyFailed: 'Copying failed. Select the text and copy it yourself.',
    tlOpensTitle: 'The fundraiser opens', tlOpensText: 'The fundraiser pays for the marketing of the campaign and the upkeep of the service.', tlOpensLink: 'See the fundraiser',
    tlEndsTitle: 'The fundraiser ends', tlEndsText: 'The fundraising period ends.',
    tlStartsTitle: 'The campaign starts', tlStartsText: 'The campaign gets going all over Finland.',
    tlOpeningTime: (weekday: string, date: string, time: string) => `${weekday} ${date}, from ${time}`, tlOpeningTitle: 'Campaign opening event',
    tlOpeningText: (cityIn: string) => `${cityIn[0].toUpperCase()}${cityIn.slice(1)}. The venue will be confirmed.`, tlOpeningLink: 'Register your interest',
    tlMarketingTitle: 'Marketing week', tlMarketingText: 'The most visible week of the campaign. The programme will be confirmed.',
    tlHere: 'We are here now', tlNext: 'Next',
    shareText: (date: string, address: string) => `Mielenosoitukset.fi brings the upcoming demonstrations from all over Finland into one calendar. The campaign starts on ${date}. Read more: ${address}`,
    fundInfo: 'About the fundraiser', fundNumber: 'Small-scale fundraiser number', fundTime: 'Period', fundArea: 'Area', fundPurpose: 'Purpose',
    fundPurposeText: 'Marketing of the campaign (stickers, posters and banners) and upkeep of the service', fundMore: 'Read more about the fundraiser',
    heroTitle: 'Mielenosoitukset.fi visible in dozens of cities',
    heroLead: 'Mielenosoitukset.fi brings demonstrations from all over Finland together in one place. The campaign makes the service known so that more and more people find information about upcoming demonstrations.',
    join: 'Join in', comeOpening: 'Come to the opening event', fundOpens: (when: string) => `The fundraiser opens on ${when}`, donateTo: 'Donate to the fundraiser',
    metaLine: (start: string, opening: string, city: string) => `The campaign starts on ${start}. The opening event is ${opening} ${city}.`,
    factsTitle: 'The campaign in brief', factStickersNum: 'about 25,000', factStickers: 'stickers: the campaign target', factBanners: 'banners, of which 8 are Pride banners', factWeek: 'marketing week',
    helpTitle: 'How you can help', helpFundPre: 'The fundraiser pays for the marketing of the campaign and the upkeep of the service. Donating is possible only once the fundraiser opens.',
    subscribeReminder: 'Get a reminder', helpFund: 'The fundraiser pays for the marketing of the campaign and the upkeep of the service.',
    volunteerTitle: 'Become a volunteer', volunteerText: 'Hand out stickers, carry a banner at Pride or help with communications.', signUp: 'Sign up',
    openingCard: (opening: string, city: string) => `The opening event is ${opening} ${city}. The venue will be confirmed.`, seeDetails: 'See the details',
    shareTitle: 'Pass it on', shareLead: 'Copy the ready-made text and send it to a group or a friend.', showText: 'Show the text',
    whatTitle: 'What it is about', stickerAlt: '2026 sticker: a QR code and the text All demonstrations at your fingertips', stickerCaption: 'Example: the 2026 sticker',
    stickersTitle: 'Stickers', stickersText: 'The goal is about 25,000 stickers in dozens of cities. The stickers carry the address of the service and a QR code.',
    bannersTitle: 'Banners and Pride visibility', bannersText: 'The campaign includes 12 banners: 8 Pride banners and 4 regular ones. The goal is that every Pride has a Mielenosoitukset.fi banner. ', readMore: 'Read more',
    upkeepTitle: 'Upkeep of the service', upkeepText: 'The calendar stays up to date and available to everyone.', spread: 'Help spread the word',
    scheduleTitle: 'Schedule',
    joinLead: (week: string) => `Even one person is enough to start. Tell us where you would like to help and we will get in touch. If you want to help during the marketing week ${week}, tell us when you sign up.`,
    volFormTitle: 'Sign up as a volunteer', volRequired: 'Name and email are required.',
    volConfirm: 'You confirm your sign-up by email. We use the data only to keep in touch about volunteering. ', privacy: 'Privacy notice',
    loadingForm: 'The form is loading. If it does not open, you can contact us: ', noscript: 'The sign-up form needs JavaScript. Your details have not been sent.',
    openingTitle: (city: string) => `Campaign opening event ${city}`, day: 'Day', time: 'Time', fromTime: (time: string) => `from ${time}`, place: 'Place', placeTbc: 'venue to be confirmed',
    openingWelcome: 'Welcome to the campaign opening event. Meet volunteers and hear what the campaign is doing. Signing up does not commit you to anything.', formLoading: 'The form is loading.',
    prideTitle: 'Make Pride visible', prideLead: 'The goal is that every Pride has a Mielenosoitukset.fi banner. We need carriers. There are 12 banners: 8 Pride banners and 4 regular ones.',
    carrier: 'Sign up as a carrier', pairPride: 'Pride banners', pairRegular: 'regular banners',
    faqTitle: 'Frequently asked questions',
    q1: 'When does the campaign start?', a1: (start: string, range: string) => `The campaign starts on ${start}. Before that, we raise funds for stickers, banners and the upkeep of the service with a small-scale fundraiser running ${range}.`,
    q2: 'What will the funds be used for?', a2: 'For the marketing of the campaign, that is stickers, posters and banners, and for the upkeep of the service. More details are on the fundraiser page.',
    q3: 'Is the fundraiser authorized?', a3: (number: string, range: string) => `It is a small-scale fundraiser with the number ${number}. The fundraising period is ${range}, and the fundraiser covers all of Finland except Åland.`,
    q4: 'How can I help without money?', a4: 'You can sign up as a volunteer, share information about the service or come to the opening event. Sharing does not require signing up.',
    q5: 'Where and when is the opening event?', a5: (opening: string, city: string, time: string) => `The campaign opening event is ${opening} ${city}, starting at ${time}. The venue will be confirmed. We will tell everyone who has registered their interest.`,
    q6: 'What data do we store when you sign up for the opening event?', a6: 'We store your email address and, if you like, your city and your answer to the ticket question. We use the data only for messages about the opening event. You can withdraw at any time. We delete the data after the opening event unless you give new consent.',
    q7: 'What is the marketing week?', a7: (week: string) => `The marketing week is ${week}, Monday to Sunday. The goal is to make it the most visible week of the campaign. The programme will be confirmed later.`,
    q8: 'How are the stickers distributed?', a8: 'You can sign up as a volunteer and tell us that you could receive the stickers for your area and help hand them out. We will contact you later. We do not promise anything yet about delivery or timing.',
    closing: 'People find Mielenosoitukset.fi only where word of it reaches. Help spread the word.',
  },
};
type Text = typeof text.fi;

function CopyShare({ text, t }: { text: string; t: Text }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setState('copied');
    } catch {
      setState('failed');
    }
  };
  return <>
    <button className="kv-btn" type="button" onClick={copy}><Icon name="copy" /> {t.copyText}</button>
    <span className="kv-copy-status" role="status">{state === 'copied' ? t.textCopied : state === 'failed' ? t.copyFailed : ''}</span>
  </>;
}

function Timeline({ schedule, milestones, urls, openingForm, t, d, locale }: { schedule: CampaignSchedule; milestones: Milestone[]; urls: CampaignPageProps['urls']; openingForm: boolean; t: Text; d: Dates; locale: AppLocale }) {
  const items: Record<Milestone['key'], { time: string; title: string; text: string; link?: { href: string; label: string } }> = {
    collectionOpens: { time: d.date(schedule.collectionStart), title: t.tlOpensTitle, text: t.tlOpensText,
      link: { href: urls.fundraising, label: t.tlOpensLink } },
    collectionEnds: { time: d.date(schedule.collectionEnd), title: t.tlEndsTitle, text: t.tlEndsText },
    campaignStarts: { time: d.date(schedule.campaignStart), title: t.tlStartsTitle, text: t.tlStartsText },
    opening: { time: t.tlOpeningTime(d.weekdayShort(schedule.openingDate), d.date(schedule.openingDate), schedule.openingTime), title: t.tlOpeningTitle,
      text: t.tlOpeningText(d.cityIn(schedule)),
      link: openingForm ? { href: '#avajaiset', label: t.tlOpeningLink } : undefined },
    marketingWeek: { time: d.range(schedule.marketingStart, schedule.marketingEnd), title: t.tlMarketingTitle, text: t.tlMarketingText },
  };
  return <ol className="kx-tl">
    {milestones.map(milestone => {
      const item = items[milestone.key];
      const className = milestone.state === 'current' || milestone.upNext ? 'kx-tl__cur' : milestone.state === 'done' ? 'kx-tl__done' : 'kx-tl__next';
      const label = milestone.state === 'current' ? t.tlHere : milestone.upNext ? t.tlNext : '';
      return <li key={milestone.key} className={className} aria-current={milestone.state === 'current' || milestone.upNext ? 'step' : undefined}>
        <span className="kx-tl__dot">{milestone.state === 'done' && <Icon name="check" />}</span>
        {label
          ? <span className="kx-here"><Icon name="location-dot" />{label}</span>
          : <span className="kx-here kx-here--empty" aria-hidden="true">&nbsp;</span>}
        <time dateTime={milestone.key === 'collectionEnds' ? schedule.collectionEnd : milestone.from}>{item.time}</time>
        <h3>{item.title}</h3>
        <p>{item.text}</p>
        {item.link && <a className="campaign-text-link" href={item.link.href}>{item.link.label}{'\u00a0'}<Arrow /></a>}
      </li>;
    })}
  </ol>;
}

export function CampaignPage({ urls, volunteer, schedule = defaultSchedule, today, shareAddress = 'mielenosoitukset.fi/kampanja', openingForm = false, serverFallback = false }: CampaignPageProps) {
  const locale = useLocale();
  const en = locale === 'en';
  const t = text[en ? 'en' : 'fi'];
  const d = dates(locale);
  const phase = campaignPhase(schedule, today);
  const s = schedule;
  const collectionRange = `${d.date(s.collectionStart)}–${d.date(s.collectionEnd)}`;
  const marketing = d.range(s.marketingStart, s.marketingEnd);
  const openingLine = d.openingLine(s.openingDate);
  const cityIn = d.cityIn(s);
  const opensShort = d.dayMonth(s.collectionStart);
  const shareText = t.shareText(d.date(s.campaignStart), shareAddress);
  const fundraisingInfo = <section id="kerays" className="kv-sec" aria-labelledby="ker"><div className="kv-trust kv-trust--compact">
    <h2 id="ker" className="kv-h2 kv-h2--compact">{t.fundInfo}</h2>
    <dl>
      <div><dt>{t.fundNumber}</dt><dd>{s.collectionNumber}</dd></div>
      <div><dt>{t.fundTime}</dt><dd>{collectionRange}</dd></div>
      <div><dt>{t.fundArea}</dt><dd>{en ? areaEn(s.area) : s.area}</dd></div>
      <div><dt>{t.fundPurpose}</dt><dd>{t.fundPurposeText}</dd></div>
    </dl>
    <a className="campaign-text-link kv-link kv-more-link" href={urls.fundraising}>{t.fundMore} <Arrow /></a>
  </div></section>;
  const helpCards = phase.collectionClosed ? 3 : 4;

  return <div className="campaign-page kv" lang={en ? 'en' : 'fi'}>
    {!serverFallback && <OpeningLink />}
    <section className="kv-hero" aria-labelledby="t">
      <div>
        <h1 id="t">{t.heroTitle}</h1>
        <p className="kv-lead">{t.heroLead}</p>
        <div className="kv-actions">
          <a className="kv-btn kv-btn--primary" href="#vapaaehtoiseksi">{t.join}</a>
          <a className="kv-btn" href="#avajaiset">{t.comeOpening}</a>
          {phase.preLaunch && <a className="kv-btn kv-btn--soft" href={urls.fundraising}><Icon name="clock" /> {t.fundOpens(opensShort)}</a>}
          {phase.collectionOpen && <a className="kv-btn kv-btn--primary" href={urls.fundraising}>{t.donateTo}</a>}
        </div>
        <p className="kv-meta"><i className="fa-regular fa-calendar" aria-hidden="true" /> {t.metaLine(d.date(s.campaignStart), openingLine, cityIn)}</p>
      </div>
      <aside className="kv-card--facts" aria-label={t.factsTitle}>
        <h2>{t.factsTitle}</h2>
        <div className="kv-fact"><b>{t.factStickersNum}</b><span>{t.factStickers}</span></div>
        <div className="kv-fact"><b>12</b><span>{t.factBanners}</span></div>
        <div className="kv-fact"><b>{d.range(s.marketingStart, s.marketingEnd, false)}</b><span>{t.factWeek} {s.marketingStart.slice(0, 4)}</span></div>
      </aside>
    </section>

    <section className="kv-sec" aria-labelledby="auta">
      <h2 id="auta">{t.helpTitle}</h2>
      <div className={`kv-help${helpCards === 3 ? ' kv-help--3' : ''}`}>
        {phase.preLaunch && <div><span className="kv-ico"><Icon name="bell" /></span><h3>{t.fundOpens(opensShort)}</h3>
          <p>{t.helpFundPre}</p>
          <a className="kv-btn" href={`${urls.fundraising}#prelaunch-title`}>{t.subscribeReminder}</a></div>}
        {phase.collectionOpen && <div><span className="kv-ico"><Icon name="hand-holding-heart" /></span><h3>{t.donateTo}</h3>
          <p>{t.helpFund}</p>
          <a className="kv-btn kv-btn--primary" href={urls.fundraising}>{t.donateTo}</a></div>}
        <div><span className="kv-ico"><Icon name="people-group" /></span><h3>{t.volunteerTitle}</h3>
          <p>{t.volunteerText}</p>
          <a className="kv-btn kv-btn--primary" href="#vapaaehtoiseksi">{t.signUp}</a></div>
        <div><span className="kv-ico"><Icon name="champagne-glasses" /></span><h3>{t.comeOpening}</h3>
          <p>{t.openingCard(openingLine, cityIn)}</p>
          <a className="kv-btn" href="#avajaiset">{openingForm ? t.tlOpeningLink : t.seeDetails}</a></div>
        <div><span className="kv-ico"><Icon name="share-nodes" /></span><h3>{t.shareTitle}</h3>
          <p>{t.shareLead}</p>
          <details><summary>{t.showText}</summary><p>{shareText}</p></details>
          {serverFallback ? null : <CopyShare text={shareText} t={t} />}</div>
      </div>
    </section>

    {phase.collectionInfoFirst && fundraisingInfo}

    <section className="kv-sec" aria-labelledby="mita">
      <h2 id="mita">{t.whatTitle}</h2>
      <div className="kv-what">
        <figure className="kx-stickerfig">
          <img src="/static/kampanja/sticker-2026-fi.png" width={1145} height={1600} loading="lazy"            alt={t.stickerAlt} />
          <figcaption>{t.stickerCaption}</figcaption>
        </figure>
        <div>
          <ul>
            <li><span className="kv-ico"><Icon name="sticky-note" /></span><div><h3>{t.stickersTitle}</h3><p>{t.stickersText}</p></div></li>
            <li><span className="kv-ico"><Icon name="flag" /></span><div><h3>{t.bannersTitle}</h3><p>{t.bannersText}<a className="kv-link" href="#pride">{t.readMore}</a></p></div></li>
            <li><span className="kv-ico"><Icon name="server" /></span><div><h3>{t.upkeepTitle}</h3><p>{t.upkeepText}</p></div></li>
          </ul>
          <div className="kv-actions"><a className="kv-btn kv-btn--primary kv-btn--wide" href="#vapaaehtoiseksi">{t.spread}</a></div>
        </div>
      </div>
    </section>

    {!phase.collectionInfoFirst && fundraisingInfo}

    <section className="kv-sec" aria-labelledby="aikataulu">
      <h2 id="aikataulu">{t.scheduleTitle}</h2>
      <Timeline schedule={s} milestones={phase.milestones} urls={urls} openingForm={openingForm} t={t} d={d} locale={locale} />
    </section>

    <section className="kv-sec" aria-labelledby="lahde"><div className="kv-vol">
      <div>
        <h2 id="lahde" className="kv-h2 kv-h2--tight">{t.join}</h2>
        <p className="kv-lead">{t.joinLead(marketing)}</p>
      </div>
      <div className="volunteer-signup campaign-signup kv-form" id="vapaaehtoiseksi">
        <h3>{t.volFormTitle}</h3>
        <p className="kv-small">{t.volRequired}</p>
        <p className="kv-small">{t.volConfirm}<a className="kv-link" href={urls.privacy}>{t.privacy}</a></p>
        {serverFallback ? <>
          <p className="campaign-loading-note">{t.loadingForm}<a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>.</p>
          <noscript><p>{t.noscript}</p></noscript>
          <fieldset className="campaign-fallback" disabled><VolunteerForm {...volunteer} /></fieldset>
        </> : <VolunteerForm {...volunteer} />}
      </div>
    </div></section>

    <section id="avajaiset" className="kv-sec" aria-labelledby="av"><div className={`kv-party${openingForm ? '' : ' kv-party--solo'}`}>
      <div>
        <h2 id="av" className="kv-h2 kv-h2--loose">{t.openingTitle(cityIn)}</h2>
        <dl className="kv-facts2">
          <div><dt>{t.day}</dt><dd>{d.weekday(s.openingDate)} {d.date(s.openingDate)}</dd></div>
          <div><dt>{t.time}</dt><dd>{t.fromTime(d.time(s.openingTime))}</dd></div>
          <div><dt>{t.place}</dt><dd>{s.openingCity}, {t.placeTbc}</dd></div>
        </dl>
        <p className="kv-lead kv-lead--small">{t.openingWelcome}</p>
      </div>
      {openingForm && (serverFallback
        ? <p className="campaign-loading-note">{t.formLoading}</p>
        : <OpeningInterestForm privacyUrl={urls.privacy} />)}
    </div></section>

    <section id="pride" className="kv-sec" aria-labelledby="pr"><div className="kv-pride">
      <div>
        <h2 id="pr" className="kv-h2 kv-h2--tight">{t.prideTitle}</h2>
        <p className="kv-lead kv-lead--small">{t.prideLead}</p>
        <div className="kv-actions"><a className="kv-btn kv-btn--primary" href={`${urls.pride ?? '/pride-nakyvaksi'}#banderolli`}>{t.carrier}</a></div>
      </div>
      <div className="kv-pairs"><div><b>8</b><span>{t.pairPride}</span></div><div><b>4</b><span>{t.pairRegular}</span></div></div>
    </div></section>

    <section className="kv-sec" aria-labelledby="ukk">
      <h2 id="ukk">{t.faqTitle}</h2>
      <div className="kv-faq">
        <details><summary>{t.q1}</summary><p>{t.a1(d.date(s.campaignStart), collectionRange)}</p></details>
        <details><summary>{t.q2}</summary><p>{t.a2}</p></details>
        <details><summary>{t.q3}</summary><p>{t.a3(s.collectionNumber, collectionRange)}</p></details>
        <details><summary>{t.q4}</summary><p>{t.a4}</p></details>
        <details><summary>{t.q5}</summary><p>{t.a5(openingLine, cityIn, d.time(s.openingTime))}</p></details>
        <details><summary>{t.q6}</summary><p>{t.a6}</p></details>
        <details><summary>{t.q7}</summary><p>{t.a7(marketing)}</p></details>
        <details><summary>{t.q8}</summary><p>{t.a8}</p></details>
      </div>
    </section>

    <section className="kv-sec kv-close"><p>{t.closing}</p><a className="kv-btn kv-btn--primary" href="#vapaaehtoiseksi">{t.spread}</a></section>
  </div>;
}
