import { documentDatesEn, informationPageText, informationUiEn } from './information';
import { useLocale } from './locale';
import type { InformationPage } from './information';
import type { SessionSummary } from './session';
import { AboutContent } from './information/AboutContent';
import { GuidesContent } from './information/GuidesContent';
import { PrivacyContent } from './information/PrivacyContent';
import { TermsContent } from './information/TermsContent';
import { TranslationContent } from './information/TranslationContent';
import './information/information.css';

const documentDates = {
  privacy: { iso: '2026-11-26', label: '26.11.2026' },
  terms: { iso: '2025-10-12', label: '12.10.2025' },
};

export default function InformationScreen({ page, session, campaign = false }: {
  page: InformationPage; session: SessionSummary; campaign?: boolean;
}) {
  const locale = useLocale();
  if (page === 'guides') return <GuidesContent />;
  const { title, description } = informationPageText(page, locale);
  const date = page === 'privacy' || page === 'terms' ? (locale === 'en' ? documentDatesEn : documentDates)[page] : null;
  const titleId = page === 'terms' ? 'terms-title' : 'information-title';
  return <article className="public-page-shell information-page" aria-labelledby={titleId}>
    <header className="public-page-header">
      <div className="public-page-header__content">
        <h1 className="public-page-header__title" id={titleId}>{title}</h1>
        <p className="public-page-header__description">{description}</p>
      </div>
      {date && <div className="public-page-header__meta">
        <span>{locale === 'en' ? informationUiEn.updated : 'Päivitetty'} <time dateTime={date.iso}>{date.label}</time></span>
      </div>}
    </header>
    <div className="public-content-stack">
      {page === 'translations' && session.translationJoin?.messages.map(({ category, message }, index) =>
        <div key={index} className={`flash-message flash-message--inline flash-${category}`}
          role={category === 'error' || category === 'danger' ? 'alert' : 'status'}>
          <span className="flash-text">{message}</span>
        </div>)}
      {page === 'info' && <AboutContent campaign={campaign} />}
      {page === 'privacy' && <PrivacyContent />}
      {page === 'terms' && <TermsContent />}
      {page === 'translations' && <TranslationContent session={session} />}
    </div>
  </article>;
}
