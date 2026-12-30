import type { AppLocale } from './config';
import type { Widen } from './locale.ts';

/**
 * Fundraising purpose copy, kept in one place so the fundraising page and
 * anything else that mentions the collection (for example the front-page bar)
 * use identical wording. The friendly text may be edited, but must never
 * narrow, widen or contradict the permit purposes in `officialPurpose`.
 */
export const fundraisingCopy = {
  /** Lead line under the page title. */
  lead: 'Pienkeräys Mielenosoitukset.fi:n tunnettuuden ja ylläpidon tueksi',
  /** Plain-language line under the page title. */
  pageLead: 'Mielenosoitukset.fi kerää rahaa tarroihin, banderolleihin ja palvelun ylläpitoon. Lahjoitus onnistuu MobilePaylla tai tilisiirrolla.',
  /** Short line for other surfaces such as the front-page bar. */
  barLine: 'Noin 25 000 tarraa ja 12 banderollia ympäri Suomen',
  whyTitle: 'Miksi tämä keräys',
  why: [
    'Liian moni kuulee mielenosoituksista vasta, kun ne ovat jo ohi.',
    'Mielenosoitusvapaus toimii vain, kun mielenosoituksista tiedetään.',
    'Mielenosoitukset.fi kokoaa Suomen mielenosoitukset yhteen paikkaan: kaikki aiheet, koko Suomi.',
    'Tarroihin tulee QR-koodi, josta pääsee suoraan palveluun.',
  ],
  planTitle: 'Mitä keräyksellä tehdään?',
  planIntro: 'Suunnitelma on suuntaa antava: määrät ovat arvioita, eivät lupauksia.',
  stickersTitle: 'Tarroja kymmeniin kaupunkeihin',
  stickersLead: 'Tarroja on suunnitteilla yhteensä noin 25\u00a0000, ja ne jaetaan kymmenissä kaupungeissa ympäri Suomen.',
  bannersTitle: 'Banderollit',
  banners: 'Kampanjaan kuuluu 12 banderollia: 8 Pride-banderollia ja 4 tavallista banderollia mielenosoituksiin ja tapahtumiin.',
  upkeepTitle: 'Palvelun pyörittäminen',
  upkeep: 'Palvelin ja sen huolto, tarvittavat asiantuntijapalvelut ja pienhankinnat pitävät Mielenosoitukset.fi:n toiminnassa.',
  purposeTitle: 'Mihin varat käytetään?',
  purposeIntro: 'Keräämme rahaa, jotta mielenosoitukset löytyvät ja palvelu pysyy toiminnassa.',
  primaryTitle: 'Ensisijaisesti',
  primary: [
    'Markkinointikampanja, joka tekee Mielenosoitukset.fi:tä tunnetuksi: tarrat, julisteet ja banderollit suunnitellaan, valmistetaan ja hankitaan.',
    'Kampanjan muut kulut, kuten matkakulut.',
    'Palvelun välttämättömät ylläpitokulut: palvelin ja sen huolto, tarvittavat asiantuntijapalvelut ja pienhankinnat.',
  ],
  secondaryTitle: 'Jos varoja jää yli',
  secondary: 'Jos varoja jää ensisijaisen käytön jälkeen, ne käytetään kansalaistoiminnan tukemiseen: mielenosoituksissa käytettävää välineistöä, kuten äänentoistolaitteita, hankitaan, kunnostetaan ja huolletaan järjestäjien yhteiseen käyttöön. Välineitä voidaan lainata Tampereen Tapahtuma- ja mediarenessanssi ry:n kautta.',
  /** Same purpose as `secondary`; the lending partner is named only in the official text. */
  secondaryFriendly: 'Jos varoja jää ensisijaisen käytön jälkeen, ne käytetään kansalaistoiminnan tukemiseen: mielenosoituksissa käytettävää välineistöä, kuten äänentoistolaitteita, hankitaan, kunnostetaan ja huolletaan järjestäjien yhteiseen käyttöön.',
  officialTitle: 'Virallinen käyttötarkoitus',
  /** The permit's purposes, in Finnish. Check against the permit's exact wording. */
  officialPrimary: 'Kerätyt varat käytetään Mielenosoitukset.fi-palvelun tunnettuuden lisäämiseen tähtäävän markkinointikampanjan toteuttamiseen ja palvelun ylläpitoon. Varoilla katetaan markkinointimateriaalien, kuten tarrojen, julisteiden ja banderollien, suunnittelu-, valmistus- ja hankintakustannukset, kampanjan muut kulut, kuten matkakulut, sekä palvelun välttämättömät ylläpitokulut: palvelin ja ylläpito, tarvittavat asiantuntijapalvelut ja pienhankinnat.',
  officialSecondary: 'Mikäli varoja jää ensisijaisen käyttötarkoituksen toteuttamisen jälkeen, ne käytetään kansalaistoiminnan tukemiseen hankkimalla, kunnostamalla ja ylläpitämällä mielenosoituksissa käytettäviä välineitä, kuten äänentoistolaitteita, järjestäjien yhteiseen käyttöön. Välineitä voidaan lainata Tampereen Tapahtuma- ja mediarenessanssi ry:n kautta.',
} as const;

const fundraisingCopyEn: Widen<typeof fundraisingCopy> = {
  lead: 'A small-scale fundraiser to support the visibility and upkeep of Mielenosoitukset.fi',
  pageLead: 'Mielenosoitukset.fi is raising money for stickers, banners and running the service. You can donate with MobilePay or a bank transfer.',
  barLine: 'About 25,000 stickers and 12 banners across Finland',
  whyTitle: 'Why this fundraiser',
  why: [
    'Too many people hear about demonstrations only after they are over.',
    'Freedom of assembly works only when people know about demonstrations.',
    'Mielenosoitukset.fi brings demonstrations from all over Finland together in one place: every topic, the whole country.',
    'The stickers will carry a QR code that leads straight to the service.',
  ],
  planTitle: 'What will the fundraiser pay for?',
  planIntro: 'The plan is indicative: the amounts are estimates, not promises.',
  stickersTitle: 'Stickers for dozens of cities',
  stickersLead: 'We are planning about 25,000 stickers in total, to be distributed in dozens of cities across Finland.',
  bannersTitle: 'Banners',
  banners: 'The campaign includes 12 banners: 8 Pride banners and 4 regular banners for demonstrations and events.',
  upkeepTitle: 'Running the service',
  upkeep: 'The server and its maintenance, the expert services needed and small purchases keep Mielenosoitukset.fi running.',
  purposeTitle: 'What will the funds be used for?',
  purposeIntro: 'We raise money so that demonstrations can be found and the service stays running.',
  primaryTitle: 'First of all',
  primary: [
    'A marketing campaign that makes Mielenosoitukset.fi known: stickers, posters and banners are designed, made and purchased.',
    'Other costs of the campaign, such as travel costs.',
    'The essential upkeep costs of the service: the server and its maintenance, the expert services needed and small purchases.',
  ],
  secondaryTitle: 'If funds are left over',
  secondary: 'If funds are left after the primary use, they will be used to support civic activity: equipment used at demonstrations, such as sound systems, will be purchased, repaired and maintained for the shared use of organizers. The equipment may be lent through Tampereen Tapahtuma- ja mediarenessanssi ry.',
  secondaryFriendly: 'If funds are left after the primary use, they will be used to support civic activity: equipment used at demonstrations, such as sound systems, will be purchased, repaired and maintained for the shared use of organizers.',
  officialTitle: 'Official purpose (unofficial translation)',
  officialPrimary: 'The funds raised will be used to carry out a marketing campaign aimed at increasing the visibility of the Mielenosoitukset.fi service and to maintain the service. The funds cover the design, production and procurement costs of marketing materials such as stickers, posters and banners, other costs of the campaign such as travel costs, and the essential upkeep costs of the service: the server and maintenance, the expert services needed and small purchases. The official text of the permit is in Finnish and is the one that applies.',
  officialSecondary: 'If funds remain after the primary purpose has been carried out, they will be used to support civic activity by purchasing, repairing and maintaining equipment used at demonstrations, such as sound systems, for the shared use of organizers. The equipment may be lent through Tampereen Tapahtuma- ja mediarenessanssi ry.',
};

export const fundraisingCopyFor = (locale: AppLocale) => locale === 'en' ? fundraisingCopyEn : fundraisingCopy as Widen<typeof fundraisingCopy>;
