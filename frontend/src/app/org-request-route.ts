import type { AppLocale } from './config';

/** Organization account requests (docs/organization-requests.md, slice O2). */
/** The request form. Must equal config.urls.orgRequest. */
export const orgRequestPath = '/organisaatiot/hae';
/** Same-origin POST target that Apache routes to Go's POST /api/organization-requests. */
export const orgRequestSubmitPath = '/organisaatiot/hae';
/** Same-origin GET of the signed-in account's requests, routed to Go. */
export const orgRequestMinePath = '/organisaatiot/hakemukset';
/** The status page. The link's fragment holds the token, so it never reaches a server. */
export const orgRequestStatusPath = '/organisaatiot/hakemus';
/** Same-origin POST that reads one request by its token, routed to Go. */
export const orgRequestStatusReadPath = '/organisaatiot/hakemus';

export const orgRequestCopy = {
  title: 'Hae organisaatiotiliä',
  description: 'Organisaatio voi ilmoittaa mielenosoituksensa omalla nimellään ja hallita tietojaan. Hakemus käsitellään ennen kuin tili avataan.',
  statusTitle: 'Hakemuksen tila',
  noscript: 'Lomake vaatii JavaScriptin. Voit myös ottaa yhteyttä ylläpitoon yhteydenottolomakkeella.',
};

export type OrgRequestSummary = {
  id: string; organization: string; represents: boolean; onboarding: boolean;
  access?: string; status: string; message?: string; created_at: string; updated_at: string;
};

export const orgRequestStatusLabels: Record<string, string> = {
  unconfirmed: 'Odottaa sähköpostin vahvistusta',
  received: 'Vastaanotettu',
  verifying: 'Organisaatiota vahvistetaan',
  in_review: 'Käsittelyssä',
  needs_info: 'Tarvitsemme lisätietoja',
  approved: 'Hyväksytty',
  rejected: 'Hylätty',
  withdrawn: 'Peruttu',
};

/** What each state means for the applicant, shown on the status page. */
export const orgRequestStatusHelp: Record<string, string> = {
  received: 'Hakemus on jonossa. Käsittelemme sen mahdollisimman pian.',
  verifying: 'Varmistamme, että organisaatio on hakemuksen takana. Ota meihin yhteyttä organisaation sähköpostista tai virallisesta somesta tai vahvista viesti, jonka lähetämme organisaatiolle.',
  in_review: 'Ylläpito käsittelee hakemusta.',
  needs_info: 'Tarvitsemme lisätietoja. Saat meiltä viestin.',
  approved: 'Hakemus hyväksyttiin. Lähetämme kutsun tilin käyttöön ottamiseen.',
  rejected: 'Hakemusta ei hyväksytty. Saat perustelut sähköpostilla. Voit pyytää päätöksen uudelleenkäsittelyä 30 päivän kuluessa.',
  withdrawn: 'Hakemus on peruttu.',
};

export const orgRequestAccessLabels: Record<string, string> = {
  organization_account: 'Organisaatiotili',
  own_account: 'Oma käyttäjätilini',
  invite: 'Kutsulinkki toiseen osoitteeseen',
};

/** Access recovery (O5): the form page and the same-origin POST Apache routes to Go's recovery endpoint. */
export const orgRecoveryPath = '/organisaatiot/palautus';
export const orgRecoverySubmitPath = '/organisaatiot/palautus';

export const orgRecoveryCopy = {
  title: 'Pyydä pääsyä organisaation tiliin',
  description: 'Jos organisaation tilin hallinnoija on vaihtunut, tiliin ei enää pääse tai siihen pitää lisätä jäsen, pyydä apua tällä lomakkeella.',
};

export const orgRecoveryNeeds: { value: string; label: string; hint: string }[] = [
  { value: 'lost_access', label: 'En pääse organisaation tiliin', hint: 'Olen organisaation puolesta, ja pääsy tiliin on kadonnut.' },
  { value: 'owner_change', label: 'Hallinnoija vaihtuu', hint: 'Organisaatiolle nimetään uusi hallinnoija.' },
  { value: 'add_member', label: 'Lisää jäsen', hint: 'Organisaation tiliin lisätään uusi henkilö.' },
];

const orgRequestCopyEn: typeof orgRequestCopy = {
  title: 'Apply for an organization account',
  description: 'An organization can submit its demonstrations under its own name and manage its details. The application is reviewed before the account is opened.',
  statusTitle: 'Application status',
  noscript: 'The form needs JavaScript. You can also contact the moderators with the contact form.',
};

const orgRequestStatusLabelsEn: Record<string, string> = {
  unconfirmed: 'Waiting for email confirmation',
  received: 'Received',
  verifying: 'Verifying the organization',
  in_review: 'Under review',
  needs_info: 'We need more information',
  approved: 'Approved',
  rejected: 'Rejected',
  withdrawn: 'Withdrawn',
};

const orgRequestStatusHelpEn: Record<string, string> = {
  received: 'The application is in the queue. We will handle it as soon as possible.',
  verifying: 'We are making sure that the organization is behind the application. Contact us from the organization\'s email address or official social media, or confirm the message we send to the organization.',
  in_review: 'The moderators are reviewing the application.',
  needs_info: 'We need more information. You will get a message from us.',
  approved: 'The application was approved. We will send an invitation to start using the account.',
  rejected: 'The application was not approved. You will get the reasons by email. You can request reconsideration of the decision within 30 days.',
  withdrawn: 'The application has been withdrawn.',
};

const orgRequestAccessLabelsEn: Record<string, string> = {
  organization_account: 'Organization account',
  own_account: 'My own user account',
  invite: 'Invitation link to another address',
};

const orgRecoveryCopyEn: typeof orgRecoveryCopy = {
  title: 'Request access to an organization account',
  description: 'If the manager of the organization account has changed, nobody can get into the account any more, or a member needs to be added to it, ask for help with this form.',
};

const orgRecoveryNeedsEn: typeof orgRecoveryNeeds = [
  { value: 'lost_access', label: 'I cannot get into the organization account', hint: 'I act on behalf of the organization and access to the account has been lost.' },
  { value: 'owner_change', label: 'The manager is changing', hint: 'A new manager is appointed for the organization.' },
  { value: 'add_member', label: 'Add a member', hint: 'A new person is added to the organization account.' },
];

/** Copy of the organization request pages in the visitor's language. */
export const orgRequestText = (locale: AppLocale) => locale === 'en'
  ? { copy: orgRequestCopyEn, statusLabels: orgRequestStatusLabelsEn, statusHelp: orgRequestStatusHelpEn, accessLabels: orgRequestAccessLabelsEn, recoveryCopy: orgRecoveryCopyEn, recoveryNeeds: orgRecoveryNeedsEn }
  : { copy: orgRequestCopy, statusLabels: orgRequestStatusLabels, statusHelp: orgRequestStatusHelp, accessLabels: orgRequestAccessLabels, recoveryCopy: orgRecoveryCopy, recoveryNeeds: orgRecoveryNeeds };
