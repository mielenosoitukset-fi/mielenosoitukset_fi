// Video guides. They are recorded on practice data only (no real people).
// To publish a new guide: upload the mp4 to cdn2 under guides/, copy its
// .fi.vtt to mielenosoitukset_fi/static/guides/ and add one line here.
export const guideVideoBase = 'https://cdn2.mielenosoitukset.fi/guides';
export const guideCaptionBase = '/static/guides';

export interface GuideVideo { id: string; title: string; minutes: number; summary: string }
export interface GuideVideoGroup { key: string; title: string; intro: string; videos: GuideVideo[] }

export const guideVideoGroups: GuideVideoGroup[] = [
  {
    key: 'account', title: 'Tili ja kirjautuminen', intro: 'Aloita tästä, jos et ole vielä kirjautunut palveluun.',
    videos: [
      { id: 'a3-tilin-luominen', title: 'Luo käyttäjätili', minutes: 3, summary: 'Rekisteröityminen ja sähköpostin vahvistus.' },
      { id: 'a4-salasanan-palautus', title: 'Palauta salasana', minutes: 3, summary: 'Uusi salasana, kun vanha on unohtunut.' },
    ],
  },
  {
    key: 'everyone', title: 'Kaikille', intro: 'Ei vaadi tiliä tai erityisiä oikeuksia.',
    videos: [
      { id: 'a1-ilmoita-mielenosoitus', title: 'Ilmoita mielenosoitus', minutes: 4, summary: 'Ilmoituslomake vaihe vaiheelta. Tiliä ei tarvita.' },
      { id: 'a2-muokkaa-tai-peruuta', title: 'Muokkaa tai peru ilmoitus', minutes: 3, summary: 'Järjestäjän linkki sähköpostissa: muokkaus ja peruutus.' },
      { id: 'a5-ehdota-muutosta', title: 'Ehdota muutosta mielenosoitukseen', minutes: 3, summary: 'Korjaus julkaistun mielenosoituksen tietoihin.' },
    ],
  },
  {
    key: 'organizations', title: 'Organisaatioille', intro: 'Järjestön tilin hakeminen ja kutsun vastaanotto.',
    videos: [
      { id: 'd1-organisaatiotili', title: 'Hae organisaatiotiliä', minutes: 4, summary: 'Organisaation tilin hakeminen.' },
      { id: 'd3-ota-kutsu-vastaan', title: 'Ota kutsu vastaan', minutes: 3, summary: 'Organisaation kutsun hyväksyminen.' },
      { id: 'd5-paasy-hukassa', title: 'Pääsy organisaation tiliin hukassa', minutes: 3, summary: 'Pyyntö uudesta hallinnoijasta, kun kukaan ei pääse tiliin.' },
    ],
  },
  {
    key: 'city-admins', title: 'Kaupunkiadmineille', intro: 'Hakemus kaupungin ilmoitusten käsittelijäksi.',
    videos: [
      { id: 'c1-kaupunkiadmin-hakemus', title: 'Hae kaupunkiadminiksi', minutes: 3, summary: 'Hakemuksen tekeminen ja seuraaminen.' },
    ],
  },
];

/** English titles and summaries. The videos and their captions are in Finnish. */
export const guideVideoGroupsEn: GuideVideoGroup[] = [
  {
    key: 'account', title: 'Account and signing in', intro: 'Start here if you have not signed in to the service yet.',
    videos: [
      { id: 'a3-tilin-luominen', title: 'Create a user account', minutes: 3, summary: 'Registering and confirming your email.' },
      { id: 'a4-salasanan-palautus', title: 'Reset your password', minutes: 3, summary: 'A new password when you have forgotten the old one.' },
    ],
  },
  {
    key: 'everyone', title: 'For everyone', intro: 'No account or special permissions needed.',
    videos: [
      { id: 'a1-ilmoita-mielenosoitus', title: 'Submit a demonstration', minutes: 4, summary: 'The submission form step by step. No account needed.' },
      { id: 'a2-muokkaa-tai-peruuta', title: 'Edit or cancel a submission', minutes: 3, summary: 'The organizer link in the email: editing and cancelling.' },
      { id: 'a5-ehdota-muutosta', title: 'Suggest a change to a demonstration', minutes: 3, summary: 'A correction to the details of a published demonstration.' },
    ],
  },
  {
    key: 'organizations', title: 'For organizations', intro: 'Applying for an organization account and accepting an invitation.',
    videos: [
      { id: 'd1-organisaatiotili', title: 'Apply for an organization account', minutes: 4, summary: 'Applying for an account for an organization.' },
      { id: 'd3-ota-kutsu-vastaan', title: 'Accept an invitation', minutes: 3, summary: 'Accepting an invitation to an organization.' },
      { id: 'd5-paasy-hukassa', title: 'Lost access to an organization account', minutes: 3, summary: 'Asking for a new manager when nobody can get into the account.' },
    ],
  },
  {
    key: 'city-admins', title: 'For city admins', intro: 'Applying to handle the submissions of a city.',
    videos: [
      { id: 'c1-kaupunkiadmin-hakemus', title: 'Apply to become a city admin', minutes: 3, summary: 'Making an application and following it.' },
    ],
  },
];
