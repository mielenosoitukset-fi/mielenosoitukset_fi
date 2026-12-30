import { DetailScreen } from '../components/detail/DetailScreen';
import type { AppConfig } from './config';
import { detailEndpoint, detailMessages, detailUrls } from './detail';
import type { DetailBootstrap, DetailSeries } from './detail-route';
import type { SessionSummary } from './session';

/** The event and series pages: the detail screen with its endpoint, links and copy, in the detail chunk. */
export default function DetailRoute({ config, session, detail, series }: {
  config: AppConfig; session: SessionSummary; detail?: DetailBootstrap; series?: DetailSeries;
}) {
  const messages = detailMessages(config.locale);
  return detail
    ? <DetailScreen
        base={{
          endpoint: detailEndpoint(config), locale: config.locale,
          authenticated: session.authenticated,
          urls: detailUrls(config), messages,
          series, initialEvent: detail.event, initialRelated: detail.related, renderedAt: detail.renderedAt,
        }}
        id={detail.id}
        canonicalUrl={detail.canonicalUrl}
        initialHref={detail.href}
      />
    : <section className="detail-error" role="alert">
        <h1>{messages.error}</h1>
        <p><a className="detail-button detail-button--primary" href={config.urls.demonstrations}>
          {messages.allEvents}
        </a></p>
      </section>;
}
