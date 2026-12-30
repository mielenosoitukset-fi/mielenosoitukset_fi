/** Existing Finnish organization-page msgids; Swedish awaits human translation. */
export const organizationCopy = {
  organization: 'Organisaatio', verified: 'Vahvistettu organisaatio', logo: 'Logo:',
  verifiedNote: 'Olemme vahvistaneet tämän organisaation.',
  verifiedHelp: 'Tätä organisaatioprofiilia hallinnoivat organisaatioon kuuluvat henkilöt.',
  stayUpdated: 'Pysy ajan tasalla',
  followIntro: 'Seuraa tätä organisaatiota ja näe sen mielenosoitukset nopeammin etusivulla ja ilmoituksissa.',
  follow: 'Seuraa', following: 'Seurataan', loading: 'Ladataan…',
  followError: 'Seurannan päivittäminen epäonnistui. Yritä uudelleen.',
  loginPrompt: 'Kirjaudu sisään seurataksesi organisaatioita ja saadaksesi ehdotuksia niiden tapahtumista.',
  login: 'Kirjaudu sisään', invited: 'Sinut on kutsuttu liittymään organisaatioon',
  inviteHelp: 'Voit hyväksyä kutsun liittyäksesi tai hylätä sen.', accept: 'Hyväksy', decline: 'Hylkää',
  contacts: 'Yhteystiedot', email: 'Sähköposti', website: 'Verkkosivut', social: 'Sosiaalinen media',
  missing: 'Puuttuvia tietoja',
  missingHelp: 'Meillä ei ole tämän organisaation kaikkia tietoja. Voit auttaa meitä parantamaan palvelua täydentämällä puuttuvat tiedot.',
  fill: 'Täydennä tiedot', toolbox: 'Työkalupakki', actions: 'Toiminnot',
  collapse: 'Pienennä työkalupakki', expand: 'Avaa työkalupakki',
  admin: 'Avaa hallintapaneelissa', edit: 'Muokkaa', remove: 'Poista', top: 'Takaisin ylös',
};

export const organizationCopyEn: typeof organizationCopy = {
  organization: 'Organization', verified: 'Verified organization', logo: 'Logo:',
  verifiedNote: 'We have verified this organization.',
  verifiedHelp: 'This organization profile is managed by people who belong to the organization.',
  stayUpdated: 'Stay up to date',
  followIntro: 'Follow this organization to see its demonstrations sooner on the front page and in notifications.',
  follow: 'Follow', following: 'Following', loading: 'Loading…',
  followError: 'Could not update following. Please try again.',
  loginPrompt: 'Sign in to follow organizations and get suggestions about their events.',
  login: 'Sign in', invited: 'You have been invited to join the organization',
  inviteHelp: 'You can accept the invitation to join or decline it.', accept: 'Accept', decline: 'Decline',
  contacts: 'Contact information', email: 'Email', website: 'Website', social: 'Social media',
  missing: 'Missing information',
  missingHelp: 'We do not have all the details for this organization. You can help us improve the service by filling in the missing details.',
  fill: 'Complete details', toolbox: 'Toolbox', actions: 'Actions',
  collapse: 'Collapse toolbox', expand: 'Open toolbox',
  admin: 'Open in admin panel', edit: 'Edit', remove: 'Delete', top: 'Back to top',
};

/** Direct messages panel. Finnish is the source; English overrides it. */
const chatFi = {
  open: 'Avaa viestit', close: 'Sulje viestit', title: 'Viestit',
  loadingMessages: 'Ladataan viestejä…', loadFailed: 'Viestien lataaminen epäonnistui.',
  loadFailedRetry: 'Viestien lataaminen epäonnistui. Yritä uudelleen.', retry: 'Yritä uudelleen',
  invitation: 'kutsui sinut mielenosoitukseen', quoteOpen: '”', quoteClose: '”', accepted: 'Hyväksytty ✅', accepting: 'Hyväksytään…', accept: 'Hyväksy kutsu',
  acceptFailed: 'Kutsun hyväksyminen epäonnistui. Yritä uudelleen.',
  connectionFailed: 'Viestiyhteys ei toimi. Yritä uudelleen.',
  sendUnconfirmed: 'Viestin lähetys jäi vahvistamatta. Tarkista keskustelu ennen uutta lähetystä.',
  connecting: 'Yhdistetään…', friends: 'Ystävät', noFriends: 'Ei ystäviä.', conversation: 'Keskustelu',
  chooseFriend: 'Valitse ensin ystävä.', me: 'Minä', attachment: 'Liite', attachmentMissing: 'Liite ei ole saatavilla.',
  message: 'Viesti', placeholder: 'Kirjoita viesti…', send: 'Lähetä', sending: 'Lähetetään…',
};
const chatEn: typeof chatFi = {
  open: 'Open messages', close: 'Close messages', title: 'Messages',
  loadingMessages: 'Loading messages…', loadFailed: 'Could not load messages.',
  loadFailedRetry: 'Could not load messages. Please try again.', retry: 'Try again',
  invitation: 'invited you to the demonstration', quoteOpen: '“', quoteClose: '”', accepted: 'Accepted ✅', accepting: 'Accepting…', accept: 'Accept invitation',
  acceptFailed: 'Could not accept the invitation. Please try again.',
  connectionFailed: 'The message connection is not working. Please try again.',
  sendUnconfirmed: 'The message was not confirmed as sent. Check the conversation before sending again.',
  connecting: 'Connecting…', friends: 'Friends', noFriends: 'No friends.', conversation: 'Conversation',
  chooseFriend: 'Choose a friend first.', me: 'Me', attachment: 'Attachment', attachmentMissing: 'The attachment is not available.',
  message: 'Message', placeholder: 'Write a message…', send: 'Send', sending: 'Sending…',
};
export const chatCopy = (locale = 'fi') => locale === 'en' ? chatEn : chatFi;
export const organizationCopyFor = (locale = 'fi') => locale === 'en' ? organizationCopyEn : organizationCopy;
