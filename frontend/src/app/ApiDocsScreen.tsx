import type { AppLocale } from './config';

export default function ApiDocsScreen({ html, toc, locale = 'fi' }: { html: string; toc: string; locale?: AppLocale }) {
  const en = locale === 'en';
  return <article className="api-docs-wrap public-page-shell" aria-labelledby="api-docs-title">
    <header className="public-page-header">
      <div className="public-page-header__content">
        <h1 className="public-page-header__title" id="api-docs-title">{en ? 'API documentation' : 'API-dokumentaatio'}</h1>
        <p className="public-page-header__description">{en ? 'Human-readable documentation for the public API.' : 'Ihmisluettava dokumentaatio julkiselle API:lle.'}</p>
      </div>
      <div className="public-page-header__meta api-docs-meta" aria-label={en ? 'API basics' : 'API:n perustiedot'}>
        <span>{en ? 'OpenAPI specification' : 'OpenAPI-määrittely'}: <a href="/api-docs/openapi.yaml">openapi.yaml</a></span>
        <span>{en ? 'Base URL' : 'Perusosoite'}: <code>/api</code></span>
      </div>
    </header>
    <div className="api-docs-layout">
      <aside className="api-docs-sidebar" aria-labelledby="api-docs-contents-title">
        <h2 id="api-docs-contents-title">{en ? 'Contents' : 'Sisältö'}</h2>
        <nav aria-label={en ? 'Contents' : 'Sisältö'} dangerouslySetInnerHTML={{ __html: toc }} />
      </aside>
      <div className="api-docs-content" dangerouslySetInnerHTML={{ __html: html }} />
    </div>
  </article>;
}
