export type DetailEvent = {
  _id: string; title: string; description: string;
  /** The description reduced to the page's vocabulary by the API; null when the API did not send it. */
  description_html?: string | null;
  date: string | null;
  /** Last day of a multi-day demonstration (YYYY-MM-DD); null for one day. */
  end_date?: string | null;
  start_time: string | null; end_time: string | null; city: string | null; address: string | null;	latitude: number | null; longitude: number | null; tags: string[]; route: string[];
	/** Public attendance total; null when the stored counter is absent. */
	likes: number | null;
  cancelled: boolean; event_type: string | null; facebook: string | null;
  img: string | null; cover_picture: string | null; preview_image: string | null; gallery_images: string[];
  cover_source?: string | null;
  organizers: { name: string | null; email: string | null; logo: string | null; is_private: boolean; website: string | null; organization_id: string | null }[];
};
export type DetailMessages = {
  follow: string; following: string; followSeries: string; followDisabled: string;
  suggestEditTitle: string; suggestEdit: string; reportOnlyTitle: string; reportOnly: string;
  loading: string; error: string; retry: string; notFound: string; allEvents: string;
  date: string; location: string; startingFrom: string; cancelled: string; description: string;
  organizers: string; noOrganizers: string; organizerProfile: string; website: string; sendEmail?: string;
  route: string; map: string; showMap: string; mapLoading: string; mapError?: string; directions: string;
  series: string; relatedTo: string; nextOccurrence: string; otherDates: string; pastDates: string;
  gallery: string; openImage: string; close: string; previous: string; next: string; imageUnavailable: string;
  calendar: string; reminder: string; report: string; invite: string; attend: string;
  loginRequired: string; share: string; copyLink: string; shareCopied: string; copyFailed: string;	login: string; email: string; emailOptional: string; reportDescription: string; markCancelled: string; sendReport: string; sendInvites: string; chooseFriends: string; noFriends: string; friendsError: string; inviteSent: string; actionError: string; sending: string; saved: string; cancelAttendance: string; anonymousOrganizer: string; noDescription: string; participants: string; participantsSingular?: string; countdown: string; participationClosed: string; facebook: string; shareFacebook: string; shareMastodon: string; shareX: string; shareLinkedIn: string; unknownTime: string;
};
/** A demonstration an admin linked as practically the same event. */
export type RelatedDemo = {
  id: string; title: string; slug?: string; date?: string; start_time?: string; city?: string; cancelled?: boolean;
  /** The series page for an occurrence of a public series; otherwise absent. */
  detail_url?: string;
};
export type Occurrence = {
  id: string; url: string; date: string; start_time?: string | null; end_time?: string | null;
  cancelled?: boolean; selected?: boolean; past?: boolean;
};
export type DetailProps = {
  id: string; endpoint: string; locale: string; canonicalUrl: string; authenticated: boolean; csrfToken?: string;
  initialAction?: 'attend' | 'invite' | null; onIntentConsumed?: () => void;
  coverSource?: string | null;
  urls: { trackView: string; listing: string; login: string; loginInvite?: string; calendar: string; reminder: string; report: string;
    invite: string; friends: string; like: string; unlike: string; attendance: string; suggestChange: string; followOrganization?: string; unfollowOrganization?: string; followRecurring?: string; unfollowRecurring?: string; organizationPrefix: string; tagPrefix: string; detailPrefix: string };
  messages: DetailMessages;
  series?: { title: string; occurrences: Occurrence[] };
  onSelect?: (id: string, url: string) => void;
  onLoaded?: (event: DetailEvent) => void;
  followedOrganizations?: string[]; followableOrganizations?: string[];
  recurringTargetId?: string | null; recurringFollowing?: boolean;
  onOrganizationFollowChange?: (id: string, following: boolean) => void;
  onRecurringFollowChange?: (following: boolean) => void;
  /**
   * Admin preview of an event the public API does not serve yet. `event` is the
   * API response, preloaded by the server. The page renders exactly as public,
   * but sends no requests, records no view and its controls do nothing.
   */
  preview?: { event: unknown };
  /** The event the server already rendered; the page starts from it and refreshes it once. */
  initialEvent?: DetailEvent;
  /** Linked demonstrations the server already read for `initialEvent`. */
  initialRelated?: RelatedDemo[];
  /** Milliseconds since the epoch at server render, so the countdown hydrates with the same text. */
  renderedAt?: number;
};
