import { createRoot, hydrateRoot } from 'react-dom/client';
import { useEffect, useRef } from 'react';
import { App, preloadRouteScreen } from './App';
import type { AppProps } from './App';
import type { AppRoute } from './routes';

/** The server resolves the route and sends it in the bootstrap, so the client needs no route table. */
type Bootstrap = Omit<AppProps, 'route'> & { route: AppRoute | null };

/** Normal document navigation owns routes, metadata and browser history.
 * React owns in-page search, filters and pagination. No home-only navigation
 * interception: every page gets its matching server head and public bootstrap.
 */
function Root(props: Bootstrap) {
  const tracked = useRef(false);
  const { route, session } = props;
  useEffect(() => {
    function activate() {
      if ((document as Document & { prerendering?: boolean }).prerendering || navigator.doNotTrack === '1') return;
      const name = route?.name;
      // Pages whose address carries a secret token never load the third-party tracker,
      // which would send the full URL off-site.
      const secretPath = name === 'password-reset' || name === 'case-answer' || name === 'cancel-link' || name === 'volunteer-confirm'
        || name === 'email-confirm' || name === 'org-invite' || name === 'follow';
      // Matomo loads only after the visitor accepts analytics cookies; consent.js shows the bar.
      if (session.matomoEnabled && !secretPath && !document.getElementById('public-app-consent')) {
        const script = document.createElement('script');
        script.id = 'public-app-consent'; script.src = '/static/js/consent.js?v=20261129-consent-2'; script.async = true;
        script.setAttribute('data-matomo', '1');
        script.setAttribute('data-matomo-src', '/static/js/matomo.js');
        document.head.appendChild(script);
      }
      // Detail/series views keep their separate demonstration-view collection.
      if (!name || !['home', 'listing', 'organization', 'cities', 'today', 'submit', 'calendar', 'calendar-year', 'pride', 'information', 'campaign', 'fundraising', 'contact', 'city-admin', 'organization-fill', 'suggest-change', 'api-docs'].includes(name)
        || !session.siteAnalyticsEnabled || tracked.current) return;
      tracked.current = true;
      try {
        navigator.sendBeacon('/api/analytics/pageview', new Blob([
          JSON.stringify({ referrer: document.referrer }),
        ], { type: 'application/json' }));
      } catch { /* Optional analytics. */ }
    }
    activate();
    document.addEventListener('prerenderingchange', activate);
    return () => document.removeEventListener('prerenderingchange', activate);
  }, [route, session.siteAnalyticsEnabled, session.matomoEnabled]);
  return route ? <App {...props} route={route} /> : null;
}

const container = document.getElementById('app');
const bootstrap = document.getElementById('app-bootstrap')?.textContent;
if (container) {
  try {
    if (!bootstrap) throw new Error('Missing app bootstrap');
    const props = JSON.parse(bootstrap) as Bootstrap;
    const route = props.route;
    if (route?.name === 'api-docs') {
      const html = document.getElementById('api-docs-page')?.innerHTML;
      if (!html) throw new Error('Missing API documentation');
      hydrateRoot(container, <Root {...props} serverPage={<div id="api-docs-page" dangerouslySetInnerHTML={{ __html: html }} />} />);
    } else if (route?.name === 'listing' && props.listing) {
      // The server rendered the first page of results; hydrate the same tree.
      const listing = props.listing;
      void import('./ListingScreen').then(({ default: ListingScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<ListingScreen route={route} config={props.config} session={props.session} listing={listing} />} />);
      }).catch(error => console.error('Could not start the listing page', error));
    } else if (route?.name === 'today' && props.listing?.page) {
      // The server rendered today's events; hydrate the same tree.
      const listing = props.listing;
      void import('./TodayScreen').then(({ default: TodayScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<TodayScreen city={route.value} listing={listing} config={props.config} session={props.session} />} />);
      }).catch(error => console.error('Could not start the today page', error));
    } else if (route?.name === 'calendar' && props.calendar?.data && props.calendar.events !== null) {
      // The server rendered the month and the selected day (a failed day read is a 503 it does not render); hydrate the same tree.
      const calendar = props.calendar;
      void import('./CalendarScreen').then(({ default: CalendarScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<CalendarScreen calendar={calendar} config={props.config} session={props.session} />} />);
      }).catch(error => console.error('Could not start the calendar', error));
    } else if (route?.name === 'cities' && props.cities && !window.location.search) {
      // The server rendered the unfiltered directory; a filtered URL falls through to a client render.
      const cities = props.cities;
      void import('../pages/CitiesPage').then(({ default: CitiesPage }) => {
        hydrateRoot(container, <Root {...props} serverPage={<CitiesPage initialData={cities} endpoint={`${props.config.apiBase}/cities`} locale={props.config.locale} />} />);
      }).catch(error => console.error('Could not start the cities page', error));
    } else if (route?.name === 'status') {
      void import('./StatusScreen').then(({ default: StatusScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<StatusScreen status={props.serviceStatus ?? null} locale={props.config.locale} />} />);
      }).catch(error => console.error('Could not start the status page', error));
    } else if (route?.name === 'information') {
      void import('./InformationScreen').then(({ default: InformationScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<InformationScreen page={route.page} session={props.session} campaign={props.campaignVisible} />} />);
      }).catch(error => console.error('Could not start information page controls', error));
    } else if (route?.name === 'suggest-change' && props.suggestionDemo) {
      const demo = props.suggestionDemo;
      void import('./SuggestChangeScreen').then(({ default: SuggestChangeScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<SuggestChangeScreen demo={demo} locale={props.config.locale} />} />);
      });
    } else if (route?.name === 'cancel-link' && props.cancelLink) {
      const link = props.cancelLink;
      const token = route.token;
      void import('./CancelLinkScreen').then(({ default: CancelLinkScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<CancelLinkScreen link={link} token={token} done={new URLSearchParams(window.location.search).get('done') ?? ''} />} />);
      }).catch(error => console.error('Could not start the cancellation page', error));
    } else if (route?.name === 'volunteer-confirm') {
      const token = route.token;
      void import('./VolunteerConfirmScreen').then(({ default: VolunteerConfirmScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<VolunteerConfirmScreen token={token} locale={props.config.locale} />} />);
      }).catch(error => console.error('Could not start the volunteer confirmation page', error));
    } else if (route?.name === 'email-confirm') {
      const token = route.token;
      void import('./EmailConfirmScreen').then(({ default: EmailConfirmScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<EmailConfirmScreen token={token} loginUrl={props.config.urls.login} locale={props.config.locale} />} />);
      }).catch(error => console.error('Could not start the e-mail confirmation page', error));
    } else if (route?.name === 'org-invite') {
      const organizationId = props.orgInvite?.organizationId ?? null;
      void import('./OrgInviteScreen').then(({ default: OrgInviteScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<OrgInviteScreen organizationId={organizationId} loginUrl={props.config.urls.login} logoutUrl={props.config.urls.logout} />} />);
      }).catch(error => console.error('Could not start the invitation page', error));
    } else if (route?.name === 'developer') {
      const appId = route.appId;
      void import('./DeveloperScreen').then(({ default: DeveloperScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<DeveloperScreen config={props.config} session={props.session} appId={appId} />} />);
      }).catch(error => console.error('Could not start the developer panel', error));
    } else if (route?.name === 'account-settings') {
      void import('./AccountSettingsScreen').then(({ default: AccountSettingsScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<AccountSettingsScreen config={props.config} session={props.session} />} />);
      }).catch(error => console.error('Could not start the settings page', error));
    } else if (route?.name === 'notifications') {
      void import('./NotificationsScreen').then(({ default: NotificationsScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<NotificationsScreen config={props.config} session={props.session} />} />);
      }).catch(error => console.error('Could not start the notifications page', error));
    } else if (route?.name === 'login') {
      void import('./LoginScreen').then(({ default: LoginScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<LoginScreen config={props.config} search={window.location.search} />} />);
      }).catch(error => console.error('Could not start the login page', error));
    } else if (route?.name === 'case-answer') {
      const token = route.token;
      void import('./CaseAnswerScreen').then(({ default: CaseAnswerScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<CaseAnswerScreen config={props.config} token={token} />} />);
      }).catch(error => console.error('Could not start the answer page', error));
    } else if (route?.name === 'password-reset') {
      const token = route.token;
      void import('./PasswordResetScreen').then(({ default: PasswordResetScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<PasswordResetScreen config={props.config} token={token} />} />);
      }).catch(error => console.error('Could not start the password reset page', error));
    } else if (route?.name === 'forced-password') {
      void import('./ForcedPasswordScreen').then(({ default: ForcedPasswordScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<ForcedPasswordScreen config={props.config} session={props.session} />} />);
      }).catch(error => console.error('Could not start the password change page', error));
    } else if (route?.name === 'forced-identity') {
      void import('./ForcedIdentityScreen').then(({ default: ForcedIdentityScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<ForcedIdentityScreen config={props.config} session={props.session} />} />);
      }).catch(error => console.error('Could not start the name change page', error));
    } else if (route?.name === 'register-next-steps') {
      void import('./RegisterNextStepsScreen').then(({ default: RegisterNextStepsScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<RegisterNextStepsScreen config={props.config} />} />);
      }).catch(error => console.error('Could not start the next steps page', error));
    } else if (route?.name === 'logout') {
      void import('./LogoutScreen').then(({ default: LogoutScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<LogoutScreen config={props.config} session={props.session} />} />);
      }).catch(error => console.error('Could not start the sign-out page', error));
    } else if (route?.name === 'register') {
      void import('./RegisterScreen').then(({ default: RegisterScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<RegisterScreen config={props.config} />} />);
      }).catch(error => console.error('Could not start the registration page', error));
    } else if (route?.name === 'password-reset-request') {
      void import('./PasswordResetRequestScreen').then(({ default: PasswordResetRequestScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<PasswordResetRequestScreen config={props.config} />} />);
      }).catch(error => console.error('Could not start the password reset page', error));
    } else if (route?.name === 'profile' && props.profile) {
      const profile = props.profile;
      const username = route.username;
      void import('./ProfileScreen').then(({ default: ProfileScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<ProfileScreen config={props.config} session={props.session} username={username} initial={profile} />} />);
      }).catch(error => console.error('Could not start the profile page', error));
    } else if (route?.name === 'organization-fill' && props.organizationFill) {
      const profile = props.organizationFill;
      void import('./OrganizationFillScreen').then(({ default: OrganizationFillScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<OrganizationFillScreen profile={profile} locale={props.config.locale} />} />);
      }).catch(error => console.error('Could not start the organization fill-in form', error));
    } else if (route?.name === 'city-admin') {
      void import('./CityAdminApplyScreen').then(({ default: CityAdminApplyScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<CityAdminApplyScreen session={props.session} apiBase={props.config.apiBase} locale={props.config.locale} />} />);
      }).catch(error => console.error('Could not start the city admin application page', error));
    } else if (route?.name === 'org-request') {
      void import('./OrgRequestScreen').then(({ default: OrgRequestScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<OrgRequestScreen session={props.session} />} />);
      }).catch(error => console.error('Could not start the organization request page', error));
    } else if (route?.name === 'org-recovery') {
      void import('./OrgRecoveryScreen').then(({ default: OrgRecoveryScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<OrgRecoveryScreen session={props.session} />} />);
      }).catch(error => console.error('Could not start the organization recovery page', error));
    } else if (route?.name === 'org-request-status') {
      void import('./OrgRequestStatusScreen').then(({ default: OrgRequestStatusScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<OrgRequestStatusScreen />} />);
      }).catch(error => console.error('Could not start the organization request status page', error));
    } else if (route?.name === 'contact') {
      void import('./ContactScreen').then(({ default: ContactScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<ContactScreen session={props.session} />} />);
      }).catch(error => console.error('Could not start the contact page', error));
    } else if (route?.name === 'follow') {
      void import('./FollowScreen').then(({ default: FollowScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<FollowScreen locale={props.config.locale} />} />);
      }).catch(error => console.error('Could not start the follow page', error));
    } else if (route?.name === 'fundraising') {
      void import('./FundraisingScreen').then(({ default: FundraisingScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<FundraisingScreen config={props.config} today={props.today ?? ''} data={props.fundraising} />} />);
      }).catch(error => console.error('Could not start the fundraising page', error));
    } else if (route?.name === 'campaign') {
      void import('./CampaignScreen').then(({ default: CampaignScreen }) => {
        hydrateRoot(container, <Root {...props} serverPage={<CampaignScreen config={props.config} today={props.today ?? ''} data={props.fundraising} />} />);
      }).catch(error => console.error('Could not start campaign page forms', error));
    } else if ((route?.name === 'detail' || route?.name === 'series') && props.detail?.event) {
      // The server rendered the event: load the detail chunk, then hydrate the same tree.
      void preloadRouteScreen(route).then(() => hydrateRoot(container, <Root {...props} />))
        .catch(error => console.error('Could not start the page', error));
    } else if (route) {
      // Browser-rendered routes: load the route's screen first (its chunk is preloaded in the head),
      // so the first render paints the page instead of a loading placeholder.
      void preloadRouteScreen(route).then(() => createRoot(container).render(<Root {...props} />))
        .catch(error => console.error('Could not start the page', error));
    }
  } catch (error) {
    console.error('Could not start the public app', error);
    container.textContent = 'Mielenosoitukset.fi · /demonstrations';
  }
}
