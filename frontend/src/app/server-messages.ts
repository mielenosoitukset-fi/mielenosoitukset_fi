import type { AppLocale } from './config';

/**
 * English wording for the answers Go and Flask send. The servers stay Finnish and add a stable
 * snake_case `code` next to `message`; an English page words the answer from the code and falls
 * back to the server text when the code is unknown. Finnish and Swedish show the server text as is.
 */
const english: Record<string, string> = {
  // Shared by the application, organization and reminder forms
  form_session_expired: 'The form session is missing or has expired. Refresh the page and try again.',
  submit_conflict: 'Similar submissions were found for this date.',
  submit_unavailable: 'The form is not available right now. Try again in a moment.',
  submit_method: 'Use the form to submit.',
  submit_origin: 'Send the submission with the form on this site.',
  submit_query: 'Send the details with the form.',
  submit_busy: 'The service is busy. Try again in a moment.',
  submit_rate_limited: 'Too many attempts. Wait a moment and try again.',
  submit_invalid_field: 'Check the form details.',
  submit_missing_fields: 'A required field is missing. Check the form and try again.',
  submit_terms_not_accepted: 'Accept the terms of use before submitting.',
  submit_invalid_image: 'The image is not valid. Use a JPEG, PNG, WebP or GIF image, at most 8 MB and 40 megapixels.',
  submit_account_step: 'Finish the required change to your account before submitting.',
  submit_session: 'Checking your session failed. Try again.',
  submit_stale_token: 'Your session has expired. Refresh the form before sending a new submission.',
  submit_save_failed: 'The submission could not be saved. Try again.',
  apply_format: 'The application could not be read. Send it with the form on this site.',
  apply_city: 'Unknown city.',
  apply_national_city: 'This city is covered by the national admin team, so city admins are not recruited for it.',
  apply_city_count: 'Choose 1 to 5 cities.',
  apply_consent: 'Accept the processing of the application before sending it.',
  apply_experience: 'Choose your organizing experience.',
  apply_about: 'Tell us about yourself and your motivation in 50 to 3000 characters.',
  apply_experience_details: 'Check the details about your experience.',
  apply_organizations: 'Check the organizations you listed.',
  apply_references: 'Check the references you listed.',
  apply_unavailable: 'The application form is not available right now. Try again in a moment.',
  apply_method: 'Use the application form.',
  apply_origin: 'Send the application with the form on this site.',
  apply_account_step: 'Finish the required change to your account before applying.',
  apply_session: 'Checking your session failed. Try again.',
  apply_sign_in: 'Sign in to apply as a city admin.',
  apply_rate_limited: 'Too many attempts. Wait a moment and try again.',
  apply_account: 'Confirm your email address before applying.',
  apply_open_exists: 'You already have an application in progress. You can follow its status on this page.',
  apply_save_failed: 'The application could not be saved. Try again.',
  org_name: 'Enter the name of the organization.',
  org_link: 'Check the address of the website or social media page.',
  org_link_count: 'Give 1 to 5 links to the organization\'s website or social media.',
  org_email: 'Check the organization\'s email address.',
  org_business_id: 'Enter the business ID like 1234567-8 or leave the field empty.',
  org_city: 'Choose a city from the list or leave the field empty.',
  org_access: 'Choose how the organization\'s account is managed.',
  org_access_sign_in: 'Sign in if you want to manage the organization with your own account.',
  org_consent: 'Accept the processing of your data so that we can handle the request.',
  org_format: 'The request could not be read. Send it with the form on this site.',
  org_logo_size: 'The logo can be at most 1 MB.',
  org_logo: 'The logo must be a PNG or JPEG image, at most 2000 × 2000 pixels.',
  org_description: 'Check the description.',
  org_applicant: 'Check your name.',
  org_applicant_email: 'Check your email address.',
  org_need: 'Choose what you need.',
  org_id: 'Check the organization ID or leave the field empty.',
  org_role: 'Check the role.',
  org_person_role: 'Choose the role the person is added with.',
  org_person_email: 'Check the person\'s email address.',
  org_invite_email: 'Check the invitation email address.',
  org_unavailable: 'The service is not available right now. Try again in a moment.',
  org_method: 'Use the form on this site.',
  org_origin: 'Send the request with the form on this site.',
  org_account_step: 'Finish the required change to your account first.',
  org_session: 'Checking your session failed. Try again.',
  org_sign_in: 'Sign in to see your application.',
  org_rate_limited: 'Too many attempts. Wait a moment and try again.',
  org_not_found: 'The application was not found. Check the link, which may also have expired.',
  org_account: 'Confirm your account\'s email address first.',
  org_open_limit: 'You already have five applications in progress. Wait until they have been handled.',
  org_pending: 'Confirmation links have already been sent to this address. Open the earlier link from your email.',
  org_save_failed: 'The request could not be saved. Try again.',
  reminder_format: 'Check the details and try again.',
  reminder_unavailable: 'The service is not available right now. Try again in a moment.',
  reminder_method: 'Use the form on the page.',
  reminder_origin: 'Send the details with the form on this site.',
  reminder_rate_limited: 'Too many attempts. Wait a moment and try again.',
  reminder_consent: 'Accept the processing of your email address before sending.',
  reminder_email: 'Check the email address.',
  reminder_save_failed: 'The request could not be saved. Try again.',
  reminder_link_invalid: 'The link has expired or has already been used. If you have already confirmed the address, you do not need to do anything.',
  follow_consent: 'Accept the use of your email address before sending.',
  follow_format: 'Choose a city or a tag.',
  follow_tag_unknown: 'That tag was not found. Choose a tag that has been used on demonstrations.',
  wrong_password: 'Wrong password.',
  wrong_code: 'Wrong code.',
  wrong_mfa_code: 'Wrong MFA code.',
  mfa_code_required: 'Enter the MFA code too.',
  opening_consent: 'Give your consent to storing your details before sending.',
  opening_format: 'Check the details and try again.',
  banner_consent: 'Give your consent to storing your details before sending.',
  banner_name: 'Enter a first name or nickname.',
  banner_format: 'One of the fields is too long. Shorten the text and try again.',
  // Account settings (Go and Flask)
  settings_saved: 'Settings updated and notification sent.',
  settings_no_changes: 'No changes to the settings.',
  settings_bad_request: 'The request was not valid.',
  settings_name_reserved: 'Admin-style names are reserved for internal use.',
  settings_name_length: 'The display name must be 1–40 characters.',
  settings_name_chars: 'The display name contains characters that are not allowed.',
  settings_city_unknown: 'Choose a city from the list.',
  // Developer panel
  developer_name_required: 'A name is required.',
  developer_text_too_long: 'The text is too long.',
  developer_app_limit: 'The maximum number of apps has been reached.',
  developer_token_invalid: 'The token could not be created with the given details.',
  developer_token_scope_unknown: 'Unknown token permissions.',
  developer_token_privileged: 'Privileged keys are created on the old developer page.',
  developer_token_scope_denied: 'The chosen permissions are not allowed for this app.',
  developer_token_limit: 'The maximum number of tokens has been reached.',
};

/** The message for an answer: English from the code on an English page, otherwise the server text. */
export function serverMessage(locale: AppLocale | string | undefined, code: unknown, fallback: string): string {
  if (locale === 'en' && typeof code === 'string' && Object.hasOwn(english, code)) return english[code];
  return fallback;
}

/** `code` and `message` from a parsed JSON answer, worded for the page locale. `fallback` is used when neither is usable. */
export function answerMessage(locale: AppLocale | string | undefined, data: unknown, fallback: string, key: 'message' | 'error' = 'message'): string {
  const raw = data && typeof data === 'object' ? data as Record<string, unknown> : {};
  const server = typeof raw[key] === 'string' ? raw[key] as string : '';
  if (locale === 'en' && typeof raw.code === 'string' && Object.hasOwn(english, raw.code)) return english[raw.code];
  return server || fallback;
}
