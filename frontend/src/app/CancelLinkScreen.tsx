import { useEffect, useState } from 'react';
import { cancelLinkText, type CancelLinkState } from './cancel-link';
import { formatIsoDate } from './format-date';
import { useLocale } from './locale';
import './information/information.css';
import './suggest-change/suggest-change.css';

const notice = (kind: 'error' | 'warning' | 'info' | 'success', children: React.ReactNode) =>
  <div className={`flash-message flash-message--inline flash-${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
    <span className="flash-text">{children}</span>
  </div>;

const copy = {
  fi: {
    all: 'Kaikki mielenosoitukset', date: 'Päivämäärä:', city: 'Kaupunki:', already: 'Mielenosoitus on jo merkitty perutuksi.',
    pending: 'Peruutuspyyntö on jo lähetetty ylläpidolle. Peruminen tulee voimaan vasta hyväksynnän jälkeen.',
    directStrong: 'Tämä on virallinen järjestäjälinkki.', directText: ' Koska yhteystieto kuuluu Mielenosoitukset.fi:ssä vahvistetulle organisaatiolle, tällä linkillä tehty peruminen tulee voimaan heti. Vahvista, että haluat perua mielenosoituksen heti.',
    requestStrong: 'Tämä linkki lähettää pyynnön ylläpidolle.', requestText: ' Mielenosoitus ei peruunnu vielä tämän lomakkeen lähettämisellä, vaan vasta jos Mielenosoitukset.fi:n ylläpito hyväksyy pyynnön. Mielenosoitus näkyy sivustolla normaalisti siihen asti.',
    doneCancelled: 'Mielenosoitus on merkitty perutuksi.', doneRequested: 'Peruutuspyyntö on lähetetty ylläpidolle.', back: 'Takaisin mielenosoitusten listaan',
    reason: 'Perumisen syy (valinnainen)', reasonPh: 'Kerro lyhyesti, miksi mielenosoitus perutaan…', cancel: 'Peruuta mielenosoitus', sendRequest: 'Lähetä peruutuspyyntö',
  },
  en: {
    all: 'All demonstrations', date: 'Date:', city: 'City:', already: 'The demonstration has already been marked as cancelled.',
    pending: 'A cancellation request has already been sent to the moderators. The cancellation takes effect only after it is approved.',
    directStrong: 'This is an official organizer link.', directText: ' Because the contact belongs to an organization verified on Mielenosoitukset.fi, a cancellation made with this link takes effect immediately. Confirm that you want to cancel the demonstration right away.',
    requestStrong: 'This link sends a request to the moderators.', requestText: ' Submitting this form does not cancel the demonstration yet. It is cancelled only if the Mielenosoitukset.fi moderators approve the request. The demonstration stays visible on the site as usual until then.',
    doneCancelled: 'The demonstration has been marked as cancelled.', doneRequested: 'The cancellation request was sent to the moderators.', back: 'Back to the demonstrations',
    reason: 'Reason for cancelling (optional)', reasonPh: 'Briefly tell us why the demonstration is being cancelled…', cancel: 'Cancel the demonstration', sendRequest: 'Send a cancellation request',
  },
};

export default function CancelLinkScreen({ link, token }: { link: CancelLinkState; token: string }) {
  const locale = useLocale();
  const t = copy[locale === 'en' ? 'en' : 'fi'];
  // Flask sends the organizer back here with ?done=… after a real submit. It counts only for a link that is now used.
  const [done, setDone] = useState('');
  useEffect(() => setDone(new URLSearchParams(window.location.search).get('done') ?? ''), []);
  const doneText = link.state === 'used' ? ({ cancelled: t.doneCancelled, cancel_requested: t.doneRequested } as Record<string, string>)[done] : undefined;
  const { title: cancelLinkTitle, lead: cancelLinkLead, errors: cancelLinkErrors } = cancelLinkText(locale);
  return <article className="public-page-shell information-page suggest-change-page" aria-labelledby="cancel-link-title">
    <header className="public-page-header"><div className="public-page-header__content">
      <h1 className="public-page-header__title" id="cancel-link-title">{cancelLinkTitle}</h1>
    </div></header>
    {link.state !== 'ready' ? <>
      {doneText ? notice('success', doneText) : notice('error', cancelLinkErrors[link.state])}
      <div className="detail-actions"><a className="detail-button" href="/demonstrations">{t.all}</a></div>
    </> : <>
      <section className="public-prose-card suggest-change-summary">
        <h2>{link.demo.title}</h2>
        <p><strong>{t.date}</strong> {locale === 'en' ? formatIsoDate('en', link.demo.date.replace(/^(\d{2})\.(\d{2})\.(\d{4})$/, '$3-$2-$1')) : link.demo.date}</p>
        <p><strong>{t.city}</strong> {link.demo.city}</p>
        <p>{cancelLinkLead}</p>
      </section>
      {link.demo.cancelled ? notice('warning', t.already)
        : link.cancellationPending ? notice('info', t.pending)
        : <>
          {link.canCancelDirectly
            ? notice('warning', <><strong>{t.directStrong}</strong>{t.directText}</>)
            : notice('info', <><strong>{t.requestStrong}</strong>{t.requestText}</>)}
          <form method="post" action={`/cancel_demonstration/${token}`} className="public-prose-card suggest-change-form">
            <div className="suggest-change-field">
              <label htmlFor="reason">{t.reason}</label>
              <textarea id="reason" name="reason" rows={3} placeholder={t.reasonPh} />
            </div>
            <div className="detail-actions">
              <button type="submit" className={`detail-button ${link.canCancelDirectly ? 'detail-button--danger' : 'detail-button--primary'}`}>
                {link.canCancelDirectly ? t.cancel : t.sendRequest}
              </button>
            </div>
          </form>
        </>}
    </>}
  </article>;
}
