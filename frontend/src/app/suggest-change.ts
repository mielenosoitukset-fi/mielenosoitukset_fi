export const suggestionTitle = 'Ehdota muutosta mielenosoitukseen';
export const suggestionLead = 'Tällä lomakkeella voit korjata tietoja tai täydentää puuttuvia yksityiskohtia. Kirjoita vain ne asiat, jotka pitäisi muuttaa. HTML-koodia ei tarvitse käyttää missään kohdassa.';

/** English display copy for the suggestion form; Finnish stays inline in the screen. */
export const suggestionCopyEn = {
  title: 'Suggest a change to a demonstration',
  lead: 'Use this form to correct details or add missing ones. Write only what should change. You do not need to use HTML anywhere.',
  summary: 'The demonstration you are updating', review: 'Moderators review the suggestion before the change is visible to everyone.',
  basics: 'Basic details', basicsLead: 'Check the title, date and times.',
  fTitle: 'Title', fTitleHelp: "For example the demonstration's official name.",
  fDate: 'Date', fDateHelp: 'Format: yyyy-mm-dd', fDatePh: 'yyyy-mm-dd',
  fStart: 'Start time', fStartHelp: 'For example 14:00',
  fEnd: 'End time', fEndHelp: 'Optional, if the end time is known.',
  place: 'Place and links', placeLead: 'Tell us where the demonstration is held and where to find more information.',
  fCity: 'City', fAddress: 'Address', fAddressHelp: 'You can enter the address of a square, park or meeting point.',
  fFacebook: 'Facebook event URL', fFacebookHelp: 'Optional link to the event page or more information.',
  routeTags: 'Route and tags',
  route: 'Route (for marches)', routePh: 'Add a waypoint, press Enter',
  routeHelp: 'Add the stops or streets of the march in order. The same street can appear more than once.',
  tags: 'Tags', tagsPh: 'Add a tag, press Enter', tagsHelp: 'Write topics without the # sign. If you add it, we remove it automatically.',
  organizers: 'Organizers', organizersLead: 'Tell us who organizes the demonstration.', current: 'Current organizers:',
  organizersPh: 'Add an organizer, press Enter',
  organizersHelp: "Enter the organizer's name. You can add an email or website in parentheses: Association (association@example.org, https://association.org).",
  description: 'Description', descriptionLead: 'Write in plain text. You do not need to, and should not, use HTML.',
  descriptionLabel: 'Description text', bold: 'Bold', italic: 'Italic', list: 'List', quote: 'Quote', link: 'Link', linkText: '[link text](https://example.com)',
  descriptionPh: 'For example, who the demonstration is for, what the theme is, where the march starts and what participants should know.',
  descriptionHelp: 'You can write plain text. If you like, you can also use simple formatting such as **bold**, lists and links.',
  message: 'Message to moderators', messageLead: 'Use this to give background to the change.',
  whyLabel: 'Why should this change be made?', whyPh: 'For example: the time changed, the address was clarified or the description needs more detail.',
  whyHelp: 'Optional, but often useful to moderators.',
  contact: 'Contact details', contactLead: 'You can leave your email address if you would like us to ask for clarification.',
  emailLabel: 'Your email address', emailHelp: 'Optional. We use this only for communication about the suggestion.',
  submit: 'Send suggestion', cancel: 'Cancel', add: 'Add', remove: 'Remove', preview: 'Preview', previewEmpty: 'Write a description to see it here.',
  notices: {
    saved: 'Your suggestion has been saved. We will review it soon. Thank you.',
    sent: 'Your suggestion has been received. Thank you.',
    cancelled: 'The demonstration has been marked as cancelled.',
    cancel_requested: 'The cancellation request was sent to the administrators.',
    empty: 'Change at least one field or write a comment before submitting.',
    failed: 'Saving the suggestion failed. Please try again.',
    too_long: 'The description is too long. Shorten it and try again.',
  } as Record<string, string>,
};

export const suggestionFields = ['title', 'date', 'start_time', 'end_time', 'city', 'address', 'facebook',
  'tags', 'route', 'organizers', 'description_markdown'] as const;
export type SuggestionDemo = { id: string; fields: Record<typeof suggestionFields[number], string>; organizersCurrent?: string };

export async function loadSuggestion(readBase: string, id: string): Promise<
  { status: 'ready'; demo: SuggestionDemo } | { status: 'not-found' } | { status: 'unavailable' }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1500);
  try {
    const response = await fetch(`${readBase}/demonstrations/${encodeURIComponent(id)}`, { signal: controller.signal });
    if (response.status === 404) return { status: 'not-found' };
    if (!response.ok) return { status: 'unavailable' };
    const payload = await response.json();
    if (typeof payload?._id !== 'string' || !/^[a-f\d]{24}$/i.test(payload._id)) return { status: 'unavailable' };
    if (payload._id.toLowerCase() !== id.toLowerCase()) return { status: 'not-found' };
    if (!payload.suggestion
      || suggestionFields.some(field => typeof payload.suggestion[field] !== 'string')) return { status: 'unavailable' };
    const fields = Object.fromEntries(suggestionFields.map(field => [field,
      /^(none|null)$/i.test(payload.suggestion[field].trim()) ? '' : payload.suggestion[field]])) as SuggestionDemo['fields'];
    return { status: 'ready', demo: { id, fields,
      ...(typeof payload.suggestion.organizers_current === 'string' ? { organizersCurrent: payload.suggestion.organizers_current } : {}) } };
  } catch {
    return { status: 'unavailable' };
  } finally {
    clearTimeout(timer);
  }
}
