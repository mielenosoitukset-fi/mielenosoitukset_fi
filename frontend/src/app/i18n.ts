import type { HeaderMessages } from '../components/header/types';
import type { CardProps } from '../components/listings/DemonstrationCard';
import type { HomeProps, QuickText } from '../pages/HomePage';
import type { AppLocale } from './config';
import type { FundraisingBarText } from './fundraising-bar';

/**
 * Public application copy.
 *
 * The React host replaces Flask's template-provided strings, so the strings it
 * needs live here. Finnish is the source catalog; English and Swedish override
 * it. This is presentation copy only: permissions, routes and validation are
 * never decided here.
 */

type CardMessages = CardProps['messages'];

/** City admin application page copy. Placeholders are functions so word order stays per language. */
export type ApplyCopy = {
  title: string; description: string;
  choose: string; groupNone: string; groupSingle: string; groupTeam: string;
  chipNone: string; chipSingle: string;
  privacyTitle: string; privacyItems: string[]; privacyLinkLead: string; privacyLinkText: string;
  coverageHint: string;
  pickFromList: string; nationallyManaged: (name: string) => string; maxCities: (max: number) => string;
  add: string; remove: (name: string) => string;
  statuses: Record<string, string>;
  mineTitle: string;
  roleTitle: string; roleItems: string[]; roleGoal: string;
  formTitle: string;
  accountNeeded: string; signIn: string; or: string; createAccount: string;
  noJsLead: string; noJsLink: string; noJsTail: string;
  openApplication: string;
  citiesLabel: string; citiesHint: string; citiesHintShort: string;
  aboutLabel: string; activism: string;
  activeLabel: string; activeHint: string;
  organizationsLabel: string; organizationsPlaceholder: string;
  experienceLabel: string; experienceChoose: string; experienceNone: string; experienceSome: string; experienceLot: string;
  experienceDetailsLabel: string;
  referencesLabel: string; referencesPlaceholder: string;
  consentLead: string; consentLink: string; consentTail: string;
  sending: string; submit: string;
  chooseOne: string; received: string; sendFailed: string; sendFailedConnection: string;
  dateLocale: string; sortLocale: string;
};

const applyFi: ApplyCopy = {
  title: 'Ryhdy kaupunkiadminiksi',
  description: 'Kaupunkiadminit tarkistavat oman paikkakuntansa mielenosoitusilmoitukset ja pitävät tiedot ajan tasalla.',
  choose: 'Valitse paikkakunta',
  groupNone: 'Tarvitsemme adminia',
  groupSingle: 'Tarvitsemme lisää admineja',
  groupTeam: 'Admintiimi on jo, varahenkilöt tervetulleita',
  chipNone: 'tarvitsee adminia',
  chipSingle: 'tarvitsee lisää admineja',
  privacyTitle: 'Miten hakemustasi käsitellään',
  privacyItems: [
    'Hakemuksesi näkevät valtakunnallinen ylläpitotiimi ja niiden paikkakuntien kaupunkiadminit, joille haet. Vain valtakunnallinen ylläpito päättää hakemuksesta.',
    'Käsittelemme tekstikenttiin kirjoittamasi tiedot, valitsemasi paikkakunnat ja käyttäjätilisi tiedot. Älä kirjoita hakemukseen muita henkilötietoja kuin suosittelijoiden nimet tai käyttäjänimet.',
    'Käytämme tietoja vain kaupunkiadmin-tehtävän arviointiin. Hyväksyminen ei anna oikeuksia itsestään: tehtävä annetaan erikseen ylläpidon hallintapaneelissa.',
    'Käsittelemätöntä hakemusta säilytetään, kunnes se on käsitelty. Hylätyn tai perutun hakemuksen tekstit poistetaan 90 päivän kuluttua päätöksestä ja hyväksytyn 365 päivän kuluttua. Jäljelle jää vain tieto hakemuksen paikkakunnista, tilasta ja päivämääristä.',
    'Voit pyytää hakemuksesi poistamista aiemmin ottamalla yhteyttä ylläpitoon.',
  ],
  privacyLinkLead: 'Lisätietoa on',
  privacyLinkText: 'tietosuojaselosteessa',
  coverageHint: 'Listan alussa ovat paikkakunnat, joilla ei vielä ole kaupunkiadminia. Voit hakea myös paikkakunnalle, jolla on jo admineja: tarvitsemme varahenkilöitä ja kierrätämme tehtäviä.',
  pickFromList: 'Valitse paikkakunta listasta.',
  nationallyManaged: name => `${name} on valtakunnallisen ylläpitotiimin hoitama, joten sille ei haeta kaupunkiadmineja.`,
  maxCities: max => `Voit valita enintään ${max} paikkakuntaa.`,
  add: 'Lisää', remove: name => `Poista ${name}`,
  statuses: { received: 'Vastaanotettu', in_review: 'Käsittelyssä', approved: 'Hyväksytty', declined: 'Hylätty', withdrawn: 'Peruttu' },
  mineTitle: 'Hakemuksesi',
  roleTitle: 'Mitä kaupunkiadmin tekee?',
  roleItems: [
    'Tarkistaa oman paikkakuntansa uudet mielenosoitusilmoitukset ja hyväksyy tai palauttaa ne.',
    'Korjaa virheitä ja peruutuksia ja vastaa ilmoittajien kysymyksiin.',
    'Toimii yhdessä paikkakunnan toisen kaupunkiadminin ja valtakunnallisen ylläpidon kanssa.',
  ],
  roleGoal: 'Tavoitteena on vähintään kaksi kaupunkiadminia paikkakuntaa kohden. Otamme hakemuksia myös paikkakunnilta, joilla on jo admineja, sillä tarvitsemme varahenkilöitä ja kierrätämme tehtäviä. Helsingin ilmoitukset käsittelee valtakunnallinen ylläpitotiimi.',
  formTitle: 'Hae kaupunkiadminiksi',
  accountNeeded: 'Hakeminen vaatii käyttäjätilin, jonka sähköpostiosoite on vahvistettu.',
  signIn: 'Kirjaudu sisään', or: 'tai', createAccount: 'luo tili',
  noJsLead: 'Hakulomake vaatii JavaScriptin. Jos se ei ole käytössä, voit', noJsLink: 'ottaa yhteyttä',
  noJsTail: 'ja kertoa, millä paikkakunnalla haluaisit auttaa.',
  openApplication: 'Sinulla on käsittelyssä oleva hakemus. Voit hakea uudelleen, kun se on käsitelty.',
  citiesLabel: 'Paikkakunnat, joilla haluat toimia', citiesHint: '1–5 paikkakuntaa.', citiesHintShort: '1–5 paikkakuntaa.',
  aboutLabel: 'Kerro itsestäsi ja siitä, miksi haluat kaupunkiadminiksi', activism: 'Aktivismi',
  activeLabel: 'Paikkakunnat, joilla olet aktiivinen', activeHint: 'Vapaaehtoinen, enintään 10.',
  organizationsLabel: 'Ryhmät tai järjestöt, joissa toimit',
  organizationsPlaceholder: 'Voit jättää tyhjäksi, jos et toimi missään ryhmässä.',
  experienceLabel: 'Kokemus mielenosoitusten tai tapahtumien järjestämisestä', experienceChoose: 'Valitse',
  experienceNone: 'Ei kokemusta', experienceSome: 'Jonkin verran', experienceLot: 'Paljon',
  experienceDetailsLabel: 'Kuvaile kokemustasi lyhyesti',
  referencesLabel: 'Suosittelijat (vapaaehtoinen)',
  referencesPlaceholder: 'Esimerkiksi paikallinen aktiivi tai sivuston käyttäjä, joka voi suositella sinua.',
  consentLead: 'Hyväksyn, että ylläpito käsittelee hakemukseni ja säilyttää sen', consentLink: 'tietosuojaselosteen',
  consentTail: 'mukaisesti.',
  sending: 'Lähetetään…', submit: 'Lähetä hakemus',
  chooseOne: 'Valitse vähintään yksi paikkakunta.',
  received: 'Kiitos, hakemuksesi on vastaanotettu. Ylläpito ottaa sinuun yhteyttä.',
  sendFailed: 'Hakemusta ei voitu lähettää. Yritä uudelleen.',
  sendFailedConnection: 'Hakemusta ei voitu lähettää. Tarkista yhteys ja yritä uudelleen.',
  dateLocale: 'fi-FI', sortLocale: 'fi',
};

const applyEn: ApplyCopy = {
  title: 'Become a city admin',
  description: 'City admins review the demonstration submissions for their own city and keep the information up to date.',
  choose: 'Choose a city',
  groupNone: 'We need an admin',
  groupSingle: 'We need more admins',
  groupTeam: 'Admin team in place, backups welcome',
  chipNone: 'needs an admin',
  chipSingle: 'needs more admins',
  privacyTitle: 'How your application is handled',
  privacyItems: [
    'Your application is visible to the national admin team and to the city admins of the cities you apply to. Only the national admin team decides on the application.',
    'We process the information you write in the text fields, the cities you choose and your user account details. Do not include personal data about other people in the application, other than the names or usernames of your references.',
    'We use the information only to assess the city admin role. Approval does not grant any rights by itself: the role is assigned separately in the admin panel.',
    'An application that has not been processed is kept until it has been processed. The texts of a declined or withdrawn application are deleted 90 days after the decision, and those of an approved application after 365 days. Only the cities, status and dates of the application remain.',
    'You can ask for your application to be deleted earlier by contacting the admin team.',
  ],
  privacyLinkLead: 'More information is in the',
  privacyLinkText: 'privacy notice',
  coverageHint: 'Cities that do not have a city admin yet are listed first. You can also apply for a city that already has admins: we need backups and we rotate duties.',
  pickFromList: 'Choose a city from the list.',
  nationallyManaged: name => `${name} is managed by the national admin team, so city admins are not recruited for it.`,
  maxCities: max => `You can choose at most ${max} cities.`,
  add: 'Add', remove: name => `Remove ${name}`,
  statuses: { received: 'Received', in_review: 'In review', approved: 'Approved', declined: 'Declined', withdrawn: 'Withdrawn' },
  mineTitle: 'Your applications',
  roleTitle: 'What does a city admin do?',
  roleItems: [
    'Reviews new demonstration submissions for their own city and approves them or sends them back.',
    'Handles corrections and cancellations and answers questions from the people who submit demonstrations.',
    'Works together with the other city admin of the city and the national admin team.',
  ],
  roleGoal: 'The goal is at least two city admins per city. We also accept applications for cities that already have admins, because we need backups and we rotate duties. Submissions for Helsinki are handled by the national admin team.',
  formTitle: 'Apply to be a city admin',
  accountNeeded: 'Applying requires a user account with a verified email address.',
  signIn: 'Sign in', or: 'or', createAccount: 'create an account',
  noJsLead: 'The application form needs JavaScript. If it is not enabled, you can', noJsLink: 'contact us',
  noJsTail: 'and tell us which city you would like to help in.',
  openApplication: 'You already have an application in progress. You can apply again once it has been processed.',
  citiesLabel: 'Cities where you want to be active', citiesHint: '1–5 cities.', citiesHintShort: '1–5 cities.',
  aboutLabel: 'Tell us about yourself and why you want to be a city admin', activism: 'Activism',
  activeLabel: 'Cities where you are active', activeHint: 'Optional, up to 10.',
  organizationsLabel: 'Groups or organizations you are part of',
  organizationsPlaceholder: 'You can leave this empty if you are not part of any group.',
  experienceLabel: 'Experience organizing demonstrations or events', experienceChoose: 'Choose',
  experienceNone: 'No experience', experienceSome: 'Some', experienceLot: 'A lot',
  experienceDetailsLabel: 'Briefly describe your experience',
  referencesLabel: 'References (optional)',
  referencesPlaceholder: 'For example a local activist or a user of the site who can recommend you.',
  consentLead: 'I agree that the admin team processes my application and keeps it in accordance with the', consentLink: 'privacy notice',
  consentTail: '.',
  sending: 'Sending…', submit: 'Send application',
  chooseOne: 'Choose at least one city.',
  received: 'Thank you, your application has been received. The admin team will contact you.',
  sendFailed: 'The application could not be sent. Please try again.',
  sendFailedConnection: 'The application could not be sent. Check your connection and try again.',
  dateLocale: 'en-GB', sortLocale: 'en',
};

/** Finnish source copy, kept as an export for callers that predate locales. */
export const cityAdminApplyCopy = applyFi;

/** Swedish has no translation yet and shows the Finnish source copy. */
export function applyCopy(locale: AppLocale): ApplyCopy {
  return locale === 'en' ? applyEn : applyFi;
}

export type Catalog = {
  meta: { title: string; homeTitle: string; description: string };
  nav: { home: string; demonstrations: string; cities: string; submit: string };
  account: { profile: string; settings: string; admin: string; logout: string; login: string; register: string };
  header: HeaderMessages;
  footer: {
    rights: string; navigation: string; info: string; privacy: string; contact: string;
    guides: string; developer: string; social: string; account: string; follow: string;
  };
  fundraising: string;
  fundraisingBar: FundraisingBarText;
  home: HomeProps['text'];
  /** Swedish inherits the Finnish copy until a translator supplies it. */
  homeQuick: QuickText;
  cards: CardMessages;
  /** City listing note where a city has fewer than two active city admins. */
  cityAdmin: { label: string; none: string; single: string; action: string; national: string; nationalNote: string };
};

const fi: Catalog = {
  meta: {
    title: 'Mielenosoitukset.fi',
    homeTitle: 'Tulevat mielenosoitukset Suomessa | Mielenosoitukset.fi',
    description: 'Mielenosoitukset.fi - Tietoa mielenosoituksista ja aktivismista Suomessa.',
  },
  nav: { home: 'Etusivu', demonstrations: 'Mielenosoitukset', cities: 'Kaupungit', submit: 'Ilmoita mielenosoituksesta' },
  account: { profile: 'Profiili', settings: 'Asetukset', admin: 'Hallintapaneeli', logout: 'Kirjaudu ulos',
    login: 'Kirjaudu sisään', register: 'Rekisteröidy' },
  header: {
    skip: 'Siirry sisältöön', home: 'Mielenosoitukset.fi - Etusivu', navigation: 'Päävalikko',
    languages: 'Kielivalinta', changeLanguage: 'Vaihda kieli:', menu: 'Valikko',
    openMenu: 'Avaa navigaatiovalikko', closeMenu: 'Sulje navigaatiovalikko', close: 'Sulje valikko',
    userMenu: 'Käyttäjävalikko', theme: 'Vaihda teemaa', lightTheme: 'Vaihda vaaleaan teemaan',
    darkTheme: 'Vaihda tummaan teemaan',
    adminWarning: 'Olet mobiililaitteella. Siirry PC:lle admintoimintojen käyttöä varten',
    notifications: 'Ilmoitukset', markRead: 'Merkitse luetuiksi', all: 'Näytä kaikki',
    empty: 'Ei ilmoituksia', loading: 'Ladataan…', loadError: 'Ilmoitusten lataaminen epäonnistui.',
    markError: 'Ilmoituksia ei voitu merkitä luetuiksi.',
    fundraising: 'Tutustu pienkeräykseen', fundraisingLang: 'fi',
  },
  footer: {
    rights: 'Kaikki oikeudet pidätetään.', navigation: 'Sivuston alatunniste',
    info: 'Tietoa sivustosta', privacy: 'Tietosuojaseloste', contact: 'Ota yhteyttä',
    guides: 'Ohjeet', developer: 'Kehittäjille', social: 'Mielenosoitukset.fi sosiaalisessa mediassa',
    account: 'Käyttäjätili', follow: 'Seuraa sähköpostilla',
  },
  fundraising: 'Tutustu pienkeräykseen',
  fundraisingBar: {
    lang: 'fi', label: 'Pienkeräys', opens: 'Pienkeräys aukeaa {date}', openUntil: 'Pienkeräys on käynnissä {date} asti',
    openShort: 'Keräys on käynnissä', readMore: 'Lue lisää', donate: 'Lahjoita', close: 'Sulje ilmoitus',
  },
  home: {
    title: 'Tulevat mielenosoitukset',
    intro: 'Mielenosoitukset.fi tarjoaa ajankohtaiset tiedot mielenosoituksista ympäri Suomen.',
    search: 'Hae mielenosoituksia', searchPlaceholder: 'Hae mielenosoituksia…', submitSearch: 'Hae',
    all: 'Kaikki mielenosoitukset', submit: 'Ilmoita mielenosoituksesta',
    calendar: 'Kalenterinäkymä', info: 'Tietoa sivustosta',
    eventsTitle: 'Poimintoja ajankohtaisista mielenosoituksista', recommendedTitle: 'Suosittelemme',
    emptyTitle: 'Ei mielenosoituksia näytettäväksi',
    empty: 'Uusia mielenosoituksia lisätään jatkuvasti. Tarkista myöhemmin uudelleen.',
    prideTitle: 'Pride näkyväksi koko Suomessa',
    prideIntro: 'Tutustu Pride näkyväksi -sivuun, katso Pride-mielenosoitukset kartalla ja lisää myös oma tapahtumasi mukaan.',
    prideLink: 'Avaa Pride näkyväksi',
    loading: 'Ladataan mielenosoituksia…',
    loadError: 'Mielenosoitusten lataaminen epäonnistui. Yritä uudelleen.',
    retry: 'Yritä uudelleen',
  },
  homeQuick: {
    nav: 'Pikavalinnat', today: 'Tänään', weekend: 'Viikonloppuna',
    all: 'Kaikki tulevat mielenosoitukset',
  },
  cards: {
    startingFrom: 'alkaen', endTime: 'Päättymisaika', cancelled: 'Peruttu', today: 'Tänään',
    loginPrompt: 'Kirjaudu sisään käyttääksesi sosiaalisia toimintoja',
    loadingFriends: 'Ladataan kavereita…', attendingSuffix: 'osallistuu', invite: 'Kutsu kavereita',
  },
  cityAdmin: {
    label: 'Kaupunkiadminit',
    none: 'Paikkakunnalla ei vielä ole omaa kaupunkiadminia, joten valtakunnallinen ylläpitotiimi tarkistaa täkäläiset ilmoitukset. Haluatko auttaa?',
    single: 'Paikkakunnalle haetaan toista kaupunkiadminia. Kiinnostaako?',
    action: 'Hae kaupunkiadminiksi',
    national: 'Valtakunnallinen tiimi',
    nationalNote: 'tarkistaa tämän paikkakunnan ilmoitukset.',
  },
};

const en: Catalog = {
  ...fi,
  meta: {
    title: 'Mielenosoitukset.fi',
    homeTitle: 'Upcoming demonstrations in Finland | Mielenosoitukset.fi',
    description: 'Mielenosoitukset.fi - Information about demonstrations and activism in Finland.',
  },
  nav: { home: 'Home', demonstrations: 'Demonstrations', cities: 'Cities', submit: 'Submit a demonstration' },
  account: { profile: 'Profile', settings: 'Settings', admin: 'Admin panel', logout: 'Sign out',
    login: 'Sign in', register: 'Register' },
  header: {
    ...fi.header,
    skip: 'Skip to content', home: 'Mielenosoitukset.fi - Home', navigation: 'Main menu',
    languages: 'Language selection', changeLanguage: 'Change language to', menu: 'Menu',
    openMenu: 'Open navigation menu', closeMenu: 'Close navigation menu', close: 'Close menu',
    userMenu: 'User menu', theme: 'Change theme', lightTheme: 'Switch to light theme',
    darkTheme: 'Switch to dark theme',
    adminWarning: 'You are on a mobile device. Use a PC for administrative features',
    notifications: 'Notifications', markRead: 'Mark as read', all: 'Show all',
    empty: 'No notifications', loading: 'Loading…', loadError: 'Could not load notifications.',
    markError: 'Notifications could not be marked as read.',
    fundraising: 'Read about the fundraiser', fundraisingLang: 'en',
  },
  footer: {
    rights: 'All rights reserved.', navigation: 'Site footer', info: 'About the site',
    privacy: 'Privacy notice', contact: 'Contact us', guides: 'Guides', developer: 'For developers',
    social: 'Mielenosoitukset.fi on social media', account: 'User account',
    follow: 'Follow by email',
  },
  fundraising: 'Read about the fundraiser',
  fundraisingBar: {
    lang: 'en', label: 'Fundraiser', opens: 'Fundraiser opens {date}', openUntil: 'Fundraiser is open until {date}',
    openShort: 'Fundraiser is open', readMore: 'Read more', donate: 'Donate', close: 'Close notice',
  },
  home: {
    title: 'Upcoming demonstrations',
    intro: 'Mielenosoitukset.fi lists current demonstrations around Finland.',
    search: 'Search for demonstrations', searchPlaceholder: 'Search demonstrations…', submitSearch: 'Search',
    all: 'All demonstrations', submit: 'Submit a demonstration',
    calendar: 'Calendar view', info: 'About the site',
    eventsTitle: 'Highlights from current demonstrations', recommendedTitle: 'We recommend',
    emptyTitle: 'No demonstrations to show',
    empty: 'New demonstrations are added continuously. Check again later!',
    prideTitle: 'Pride visibility across Finland',
    prideIntro: 'Visit the Pride visibility page, view Pride demonstrations on the map and add your own event.',
    prideLink: 'Open Pride visibility',
    loading: 'Loading demonstrations...',
    loadError: 'Could not load demonstrations. Please try again.',
    retry: 'Try again',
  },
  homeQuick: {
    nav: 'Quick links', today: 'Today', weekend: 'This weekend',
    all: 'All upcoming demonstrations',
  },
  cards: {
    startingFrom: 'onwards', endTime: 'Ends at', cancelled: 'Cancelled', today: 'Today',
    loginPrompt: 'Sign in to use social features', loadingFriends: 'Loading friends...',
    attendingSuffix: 'is attending', invite: 'Invite friends',
  },
  cityAdmin: {
    label: 'City admins',
    none: 'This city does not have its own city admin yet, so the national admin team reviews submissions from here. Would you like to help?',
    single: 'We are looking for a second city admin for this city. Interested?',
    action: 'Apply to be a city admin',
    national: 'The national team',
    nationalNote: 'reviews submissions for this city.',
  },
};

const sv: Catalog = {
  ...fi,
  meta: {
    title: 'Mielenosoitukset.fi',
    homeTitle: 'Kommande demonstrationer i Finland | Mielenosoitukset.fi',
    description: 'Mielenosoitukset.fi - Information om demonstrationer och aktivism i Finland.',
  },
  nav: { home: 'Framsidan', demonstrations: 'Demonstrationer', cities: 'Städer', submit: 'Anmäl en demonstration' },
  account: { profile: 'Profil', settings: 'Inställningar', admin: 'Administrationspanel', logout: 'Logga ut',
    login: 'Logga in', register: 'Registrera dig' },
  header: {
    ...fi.header,
    skip: 'Gå till innehållet', home: 'Mielenosoitukset.fi - Framsidan', navigation: 'Huvudmeny',
    languages: 'Språkval', changeLanguage: 'Byt språk till', menu: 'Meny',
    openMenu: 'Öppna navigationsmenyn', closeMenu: 'Stäng navigationsmenyn', close: 'Stäng menyn',
    userMenu: 'Användarmenyn', theme: 'Byt tema', lightTheme: 'Byt till ljust tema',
    darkTheme: 'Byt till mörkt tema',
    adminWarning: 'Du använder en mobil enhet. Gå till en dator för administrativa funktioner',
    notifications: 'Aviseringar', markRead: 'Markera som lästa', all: 'Visa alla',
    empty: 'Inga aviseringar', loading: 'Laddar…', loadError: 'Det gick inte att ladda',
    markError: 'Aviseringarna kunde inte markeras som lästa.',
  },
  footer: {
    rights: 'Alla rättigheter förbehållna.', navigation: 'Sidfot', info: 'Om webbplatsen',
    privacy: 'Dataskyddsbeskrivning', contact: 'Kontakta oss', guides: 'Anvisningar',
    developer: 'För utvecklare', social: 'Mielenosoitukset.fi i sociala medier', account: 'Användarkonto',
    follow: 'Följ via e-post',
  },
  fundraising: 'Läs om insamlingen',
  // Finnish until a human translator provides this copy.
  fundraisingBar: fi.fundraisingBar,
  home: {
    title: 'Kommande demonstrationer',
    intro: 'Mielenosoitukset.fi samlar aktuella demonstrationer runt om i Finland.',
    search: 'Sök demonstrationer', searchPlaceholder: 'Sök demonstrationer...', submitSearch: 'Sök',
    all: 'Alla demonstrationer', submit: 'Anmäl en demonstration',
    calendar: 'Kalendervy', info: 'Om webbplatsen',
    eventsTitle: 'Urval av aktuella demonstrationer', recommendedTitle: 'Vi rekommenderar',
    emptyTitle: 'Inga demonstrationer att visa',
    empty: 'Nya demonstrationer läggs till hela tiden. Kontrollera igen senare!',
    prideTitle: 'Pride synligt i hela Finland',
    prideIntro: 'Besök sidan Pride synligt, se Pride-demonstrationer på kartan och lägg till ditt eget evenemang.',
    prideLink: 'Öppna Pride synligt',
    loading: 'Laddar demonstrationer...',
    loadError: 'Det gick inte att ladda demonstrationer. Försök igen.',
    retry: 'Försök igen',
  },
  cards: {
    startingFrom: 'och framåt', endTime: 'Sluttid', cancelled: 'Inställd', today: 'Idag',
    loginPrompt: 'Logga in för att använda sociala funktioner', loadingFriends: 'Laddar vänner...',
    attendingSuffix: 'deltar', invite: 'Bjud in vänner',
  },
  // Finnish until human translators provide Swedish copy.
  cityAdmin: fi.cityAdmin,
};

const catalogs: Record<AppLocale, Catalog> = { fi, en, sv };

export function catalog(locale: AppLocale): Catalog {
  return catalogs[locale] ?? fi;
}
