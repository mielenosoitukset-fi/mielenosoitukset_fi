import type { PublicOrganization } from '../components/organization/types';
import type { SuggestionDemo } from './suggest-change';
import type { ServiceStatus } from './status';
import type { CancelLinkState } from './cancel-link';
import type { ProfileInitial } from './profile-route';
import type { CardProps } from '../components/listings/DemonstrationCard';
import { SiteHeader } from '../components/header/SiteHeader';
import { FundraisingBar } from '../components/fundraising/FundraisingBar';
import type { HomeData } from '../pages/HomePage';
import type { AppConfig } from './config';
import type { DetailBootstrap, DetailSeries } from './detail-route';
import { SiteFooter } from './Footer';
import { useSession } from './useSession';
import { headerProps } from './header-props';
import { catalog } from './i18n';
import { LocaleContext } from './locale';
import type { AppRoute } from './routes';
import type { SessionSummary } from './session';
import { lazy, Suspense } from 'react';
import type { ReactNode } from 'react';
import type { ListingBootstrap } from './listing';
import type { OrganizationBootstrap } from './organization';
import type { CitiesData } from './cities';
import type { SubmitBootstrap } from './submit';
import type { CalendarBootstrap } from './calendar';
import { routeScreen } from './route-screen';

const ListingScreen = lazy(() => import('./ListingScreen'));
const OrganizationScreen = lazy(() => import('./OrganizationScreen'));
const CitiesPage = lazy(() => import('../pages/CitiesPage'));
const TodayScreen = lazy(() => import('./TodayScreen'));
const SubmitScreen = lazy(() => import('./SubmitScreen'));
const CalendarScreen = lazy(() => import('./CalendarScreen'));
const YearCalendarScreen = lazy(() => import('./YearCalendarScreen'));
const GodScreen = lazy(() => import('./GodScreen'));
const PrideScreen = lazy(() => import('./PrideScreen'));
// The front page and event pages render in the browser: their screens are
// preloaded before the first render (see `preloadRouteScreen`), not suspended.
const HomePage = routeScreen(() => import('../pages/HomePage').then(module => module.HomePage));
const DetailRoute = routeScreen(() => import('./DetailRoute').then(module => module.default));

/** Loads the chunk of a route whose screen the shell renders itself, so the first render does not suspend. */
export function preloadRouteScreen(route: AppRoute): Promise<unknown> {
  if (route.name === 'home') return HomePage.preload();
  if (route.name === 'detail' || route.name === 'series') return DetailRoute.preload();
  return Promise.resolve();
}

export type AppProps = {
  config: AppConfig;
  session: SessionSummary;
  route: AppRoute;
  path: string;
  /** Server-resolved event for the detail route; absent on other pages. */
  detail?: DetailBootstrap;
  /** Series navigation for the `/children` route. */
  series?: DetailSeries;
  /** Server-read home batch, so cards paint without a second request. */
  home?: HomeData | null;
  listing?: ListingBootstrap;
  organization?: OrganizationBootstrap;
  cities?: CitiesData | null;
  submission?: SubmitBootstrap;
  calendar?: CalendarBootstrap;
  /** A page rendered on the server and hydrated, such as the information pages. */
  serverPage?: ReactNode;
  /** Helsinki date the server used for the fundraising page, so hydration matches. */
  today?: string;
  fundraising?: Record<string, unknown> | null;
  /** Whether the /info page may promote the campaign: published, or the visitor can preview it. */
  campaignVisible?: boolean;
  /** The organization whose details the fill-in page suggests changes to. */
  organizationFill?: PublicOrganization;
  suggestionDemo?: SuggestionDemo;
  serviceStatus?: ServiceStatus | null;
  cancelLink?: CancelLinkState;
  /** The organization named in an invitation link, or null when the link has none. */
  orgInvite?: { organizationId: string | null };
  /** The public part of the profile for the profile route, read on the server. */
  profile?: ProfileInitial;
};

/** Keeps the footer below the first screen while a route chunk loads, so it does not jump (CLS) when the page renders. */
const ROUTE_PLACEHOLDER = { minHeight: '100svh' } as const;

function cardProps(config: AppConfig, session: SessionSummary, text: ReturnType<typeof catalog>): CardProps {
  return {
    authenticated: session.authenticated,
    locale: config.locale,
    attendanceEndpoint: config.urls.attendance,
    detailUrl: config.urls.detail,
    seriesUrl: config.urls.series,
    tagUrl: config.urls.tag,
    messages: text.cards,
  };
}

/** One public application shell: shared header, routed page content, footer. */
export function App({ config, session, route, path, detail, series, home, listing, organization, cities, submission, calendar, serverPage }: AppProps) {
  const text = catalog(config.locale);
  // Only after a failed server session read: ask the bridge once so the shell does not show guest buttons to a signed-in visitor.
  const shell = useSession(session, { endpoint: config.urls.authMe, refreshOnMount: Boolean(session.unverified) }).session;
  return <LocaleContext.Provider value={config.locale}>
    {/* First in the DOM so the first Tab stop skips the banner too (rule A22). */}
    <a href="#main-content" className="skip-link">{text.header.skip}</a>
    {route.name !== 'fundraising' && session.fundraisingBar.enabled
      && <FundraisingBar bar={session.fundraisingBar} fundraisingUrl={config.urls.fundraising} text={text.fundraisingBar} />}
    <SiteHeader {...headerProps(config, shell, text, path)} skipLink={false} hydrating={route.name === 'listing' || route.name === 'cities' || (route.name === 'today' && Boolean(listing?.page)) || (route.name === 'calendar' && Boolean(calendar?.data) && calendar?.events !== null) || route.name === 'api-docs' || route.name === 'status' || route.name === 'information' || route.name === 'campaign' || route.name === 'fundraising' || route.name === 'contact' || route.name === 'follow' || route.name === 'city-admin' || route.name === 'organization-fill' || route.name === 'suggest-change' || route.name === 'cancel-link' || route.name === 'volunteer-confirm' || route.name === 'email-confirm' || route.name === 'org-invite' || route.name === 'developer' || route.name === 'profile' || route.name === 'account-settings' || route.name === 'password-reset-request' || route.name === 'login' || route.name === 'notifications' || route.name === 'register' || route.name === 'password-reset' || route.name === 'case-answer' || route.name === 'logout' || route.name === 'register-next-steps' || route.name === 'forced-password' || route.name === 'forced-identity' || ((route.name === 'detail' || route.name === 'series') && Boolean(detail?.event))} />
    <main className={`container-main-content ${route.name === 'submit' ? 'submit-workspace' : route.name === 'detail' || route.name === 'series' ? 'public-detail-main' : 'public-layout-wide'}`} id="main-content" tabIndex={-1}>
      {serverPage}
      {route.name === 'god-auth' && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading sign-in…' : 'Ladataan kirjautumista…'}</p>}><GodScreen /></Suspense>}
      {route.name === 'calendar' && calendar && !serverPage && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading calendar…' : 'Ladataan kalenteria…'}</p>}>
        <CalendarScreen calendar={calendar} config={config} session={session} />
      </Suspense>}
      {route.name === 'calendar-year' && calendar && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading calendar…' : 'Ladataan kalenteria…'}</p>}>
        <YearCalendarScreen calendar={calendar} locale={config.locale} />
      </Suspense>}
      {route.name === 'submit' && submission && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading form…' : 'Ladataan lomaketta…'}</p>}>
        <SubmitScreen config={config} submission={submission} />
      </Suspense>}
      {route.name === 'cities' && !serverPage && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading cities…' : 'Ladataan kaupunkeja…'}</p>}>
        <CitiesPage initialData={cities ?? null} endpoint={`${config.apiBase}/cities`} locale={config.locale} />
      </Suspense>}
      {route.name === 'today' && !serverPage && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading demonstrations…' : 'Ladataan mielenosoituksia…'}</p>}>
        <TodayScreen city={route.value} listing={listing} config={config} session={session} />
      </Suspense>}
      {route.name === 'organization' && organization && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading organization…' : 'Ladataan organisaatiota…'}</p>}>
        <OrganizationScreen key={path} organization={organization} config={config} session={session} />
      </Suspense>}
      {route.name === 'pride' && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading demonstrations…' : 'Ladataan mielenosoituksia…'}</p>}>
        <PrideScreen config={config} session={session} listing={listing} />
      </Suspense>}
      {route.name === 'listing' && !serverPage && <Suspense fallback={<p role="status" style={ROUTE_PLACEHOLDER}>{config.locale === 'en' ? 'Loading demonstrations…' : 'Ladataan mielenosoituksia…'}</p>}>
        <ListingScreen key={path} route={route} config={config} session={session} listing={listing} />
      </Suspense>}
      {route.name === 'home' && <Suspense fallback={<div style={ROUTE_PLACEHOLDER} />}><HomePage
        endpoint={config.homeApi}
        locale={config.locale}
        initialData={home ?? null}
        cards={cardProps(config, session, text)}
        urls={{
          all: config.urls.demonstrations, submit: config.urls.submit, calendar: config.urls.calendar,
          info: config.urls.info, pride: config.urls.pride,
        }}
        text={text.home}
        quick={{ todayUrl: config.urls.today, text: text.homeQuick }}
      /></Suspense>}
      {(route.name === 'detail' || route.name === 'series') && <Suspense fallback={<div style={ROUTE_PLACEHOLDER} />}>
        <DetailRoute config={config} session={session} detail={detail} series={series} />
      </Suspense>}
    </main>
    <SiteFooter config={config} session={shell} text={text} hideLogout={route.name === 'logout'} />
  </LocaleContext.Provider>;
}
