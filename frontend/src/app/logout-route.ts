// Sign-out confirmation, GET /users/auth/logout. Only the page moves to React. Prefetches and
// non-navigation fetches still reach Flask (Apache sends only navigations here), a signed-out
// visitor is sent to the login page, and the POST that ends the session, its token check and
// the Hallinto logout stay in the Flask handler.
import type { AppLocale } from './config';
export const logoutPath = '/users/auth/logout';

export const logoutCopy = {
  title: 'Haluatko kirjautua ulos?',
  lead: 'Kun kirjaudut ulos, istuntosi päättyy tässä selaimessa.',
  submit: 'Kirjaudu ulos',
  cancel: 'Peruuta',
};

export const logoutCopyEn: Record<keyof typeof logoutCopy, string> = {
  title: 'Do you want to sign out?',
  lead: 'When you sign out, your session ends in this browser.',
  submit: 'Sign out',
  cancel: 'Cancel',
};
export const logoutCopyFor = (locale: AppLocale): Record<keyof typeof logoutCopy, string> => locale === 'en' ? logoutCopyEn : logoutCopy;
