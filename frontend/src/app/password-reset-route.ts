// Password reset request page, GET /users/auth/password_reset_request. The form is plain
// HTML that posts to the unchanged Flask handler, which always answers with the same
// notice (no account enumeration), queues the mail and redirects to the login page.
import type { AppLocale } from './config';
export const passwordResetRequestPath = '/users/auth/password_reset_request';

export const passwordResetRequestCopy = {
  title: 'Unohtuiko salasanasi?',
  lead: 'Syötä sähköpostiosoitteesi, niin lähetämme sinulle salasanan palautusohjeet',
  emailLabel: 'Sähköpostiosoite',
  emailPlaceholder: 'nimi@esimerkki.fi',
  emailHint: 'Käytä Mielenosoitukset.fi-palvelussa käyttämääsi sähköpostiosoitetta',
  submit: 'Lähetä palautuslinkki',
  remembered: 'Muistitko salasanasi?',
  backToLogin: 'Takaisin kirjautumiseen',
  footer: 'Saat sähköpostin muutaman minuutin sisällä, jos tilisi on olemassa',
};

export const passwordResetRequestCopyEn: Record<keyof typeof passwordResetRequestCopy, string> = {
  title: 'Forgot your password?',
  lead: 'Enter your email address and we will send you password reset instructions.',
  emailLabel: 'Email address',
  emailPlaceholder: 'name@example.com',
  emailHint: 'Use the email address you use with Mielenosoitukset.fi.',
  submit: 'Send reset link',
  remembered: 'Remembered your password?',
  backToLogin: 'Back to sign-in',
  footer: 'You will receive an email within a few minutes if your account exists.',
};
export const passwordResetRequestCopyFor = (locale: AppLocale): Record<keyof typeof passwordResetRequestCopy, string> => locale === 'en' ? passwordResetRequestCopyEn : passwordResetRequestCopy;
