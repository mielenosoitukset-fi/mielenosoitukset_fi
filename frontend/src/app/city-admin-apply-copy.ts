import type { AppLocale } from './config';

// The city admin application page's copy, kept out of the shared catalog in
// i18n.ts so the public app entry does not carry it to every page.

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
