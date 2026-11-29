// Steps an administrator can require before an account is used again:
// GET /users/auth/forced_pwd_reset/ and GET /users/auth/forced_identity_change/.
// Only the pages move to React. Flask keeps every check, the change itself, the log rows,
// the confirmation mail and the redirect to the next step; it also keeps a flagged account
// on these pages until the steps are done.
import type { AppLocale } from './config';
export const forcedPasswordPath = '/users/auth/forced_pwd_reset/';
export const forcedIdentityPath = '/users/auth/forced_identity_change/';

export const forcedPasswordCopy = {
  title: 'Vaihda salasana',
  lead: 'Ylläpito edellyttää uutta salasanaa ennen kuin voit jatkaa palvelun käyttöä.',
  password: 'Uusi salasana',
  passwordPlaceholder: 'Syötä vahva salasana',
  confirm: 'Vahvista salasana',
  confirmPlaceholder: 'Syötä salasana uudelleen',
  showPassword: 'Näytä salasana',
  generate: 'Luo vahva salasana',
  generated: 'Salasana on luotu ja näkyy kentässä. Tallenna se salasanojen hallintaan.',
  requirements: 'Salasanan vaatimukset',
  reqLength: 'Vähintään 12 merkkiä pitkä',
  reqCategories: 'Vähintään 3 seuraavista: pieni kirjain, iso kirjain, numero, erikoismerkki',
  reqIdentity: 'Ei saa sisältää käyttäjätunnusta tai sähköpostiosoitetta (tarkistetaan lähetettäessä)',
  met: 'täytetty',
  notMet: 'ei täytetty',
  mismatch: 'Salasanat eivät täsmää',
  match: 'Salasanat täsmäävät',
  fixErrors: 'Korjaa merkityt kohdat ennen jatkamista.',
  submit: 'Vaihda salasana',
};

export const forcedPasswordCopyEn: Record<keyof typeof forcedPasswordCopy, string> = {
  title: 'Change password',
  lead: 'An administrator requires a new password before you can continue using the service.',
  password: 'New password',
  passwordPlaceholder: 'Enter a strong password',
  confirm: 'Confirm password',
  confirmPlaceholder: 'Enter the password again',
  showPassword: 'Show password',
  generate: 'Generate a strong password',
  generated: 'A password was generated and is shown in the field. Save it in your password manager.',
  requirements: 'Password requirements',
  reqLength: 'At least 12 characters long',
  reqCategories: 'At least 3 of these: lowercase letter, uppercase letter, number, special character',
  reqIdentity: 'Must not contain your username or email address (checked on submit)',
  met: 'met',
  notMet: 'not met',
  mismatch: 'The passwords do not match',
  match: 'The passwords match',
  fixErrors: 'Fix the marked fields before continuing.',
  submit: 'Change password',
};
export const forcedPasswordCopyFor = (locale: AppLocale): Record<keyof typeof forcedPasswordCopy, string> => locale === 'en' ? forcedPasswordCopyEn : forcedPasswordCopy;

export const forcedIdentityCopy = {
  title: 'Valitse uudet nimet',
  lead: 'Valitse uusi käyttäjätunnus ja näyttönimi, ennen kuin voit jatkaa palvelun käyttöä.',
  reserved: 'Admin ja @Admin ovat varattuja palvelun ylläpidolle.',
  username: 'Uusi käyttäjätunnus',
  usernameHint: '3–30 merkkiä: pieniä kirjaimia, numeroita, alaviivoja ja yhdysmerkkejä. Ei kahta alaviivaa tai yhdysmerkkiä peräkkäin, ei alussa eikä lopussa.',
  displayname: 'Uusi näyttönimi',
  displaynameHint: '2–80 merkkiä. Näkyy muille palvelussa.',
  checking: 'Tarkistetaan saatavuutta…',
  available: 'Käyttäjätunnus on vapaa',
  taken: 'Käyttäjätunnus on varattu',
  invalidUsername: 'Käyttäjätunnus ei kelpaa',
  checkFailed: 'Saatavuutta ei voitu tarkistaa. Voit silti jatkaa.',
  displaynameLength: 'Näyttönimen tulee olla 2–80 merkkiä pitkä.',
  fixErrors: 'Korjaa merkityt kohdat ennen jatkamista.',
  submit: 'Tallenna uudet nimet',
};

export const forcedIdentityCopyEn: Record<keyof typeof forcedIdentityCopy, string> = {
  title: 'Choose new names',
  lead: 'Choose a new username and display name before you can continue using the service.',
  reserved: 'Admin and @Admin are reserved for the service administrators.',
  username: 'New username',
  usernameHint: '3–30 characters: lowercase letters, numbers, underscores and hyphens. No two underscores or hyphens in a row, and none at the start or end.',
  displayname: 'New display name',
  displaynameHint: '2–80 characters. Visible to others in the service.',
  checking: 'Checking availability…',
  available: 'The username is available',
  taken: 'The username is taken',
  invalidUsername: 'The username is not valid',
  checkFailed: 'Availability could not be checked. You can still continue.',
  displaynameLength: 'The display name must be 2–80 characters long.',
  fixErrors: 'Fix the marked fields before continuing.',
  submit: 'Save new names',
};
export const forcedIdentityCopyFor = (locale: AppLocale): Record<keyof typeof forcedIdentityCopy, string> => locale === 'en' ? forcedIdentityCopyEn : forcedIdentityCopy;

export const forcedCommonCopy = {
  help: 'Tarvitsetko apua? Ota yhteyttä:',
  helpEmail: 'tuki@mielenosoitukset.fi',
  logoutLead: 'Etkö halua jatkaa nyt?',
  logout: 'Kirjaudu ulos',
};

export const forcedCommonCopyEn: Record<keyof typeof forcedCommonCopy, string> = {
  help: 'Need help? Contact:',
  helpEmail: 'tuki@mielenosoitukset.fi',
  logoutLead: 'Not ready to continue now?',
  logout: 'Sign out',
};
export const forcedCommonCopyFor = (locale: AppLocale): Record<keyof typeof forcedCommonCopy, string> => locale === 'en' ? forcedCommonCopyEn : forcedCommonCopy;

export type ForcedSteps = { password: boolean; identity: boolean } | undefined;

/**
 * Where a signed-in visitor goes instead of this page, or null to show it. Same order as
 * Flask: the password first, then the names; with nothing required, the settings page.
 * Unknown flags (an older session answer) show the page and leave the decision to Flask.
 */
export function forcedRedirect(page: 'password' | 'identity', forced: ForcedSteps, settingsUrl: string): string | null {
  if (!forced) return null;
  if (page === 'password') {
    if (forced.password) return null;
    return forced.identity ? forcedIdentityPath : settingsUrl;
  }
  if (forced.password) return forcedPasswordPath;
  return forced.identity ? null : settingsUrl;
}

/** Same bounds as Flask's display-name check, after trimming. */
export function displaynameOk(value: string): boolean {
  const name = value.trim();
  return name.length >= 2 && name.length <= 80;
}
