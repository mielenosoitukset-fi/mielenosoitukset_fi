import { useEffect, useRef, useState } from 'react';
import { formatIsoDate } from './format-date';
import { suggestionCopyEn, suggestionLead, suggestionTitle, type SuggestionDemo } from './suggest-change';
import ListEditor from './suggest-change/ListEditor';
import MarkdownPreview from './suggest-change/MarkdownPreview';
import { SuggestionNoticeBanner } from './suggestion-notice';
import './information/information.css';
import './suggest-change/suggest-change.css';

export default function SuggestChangeScreen({ demo, locale = 'fi' }: { demo: SuggestionDemo; locale?: string }) {
  const en = locale === 'en';
  const c = suggestionCopyEn;
  const t = (fi: string, english: string) => en ? english : fi;
  const [description, setDescription] = useState(demo.fields.description_markdown);
  const [notices, setNotices] = useState<{ category: string; message: string }[]>([]);
  useEffect(() => {
    // Flask redirects back here with a flashed error when a submission is empty or fails.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    void fetch('/get_flash_messages', { credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
      headers: { Accept: 'application/json' } }).then(async response => {
      if (!response.ok) return;
      const value = await response.json() as { messages?: unknown };
      if (!Array.isArray(value.messages)) return;
      setNotices(value.messages.filter((item): item is { category?: unknown; message: string } => !!item
        && typeof item === 'object' && typeof (item as { message?: unknown }).message === 'string')
        .slice(0, 5).map(item => ({
          category: typeof item.category === 'string' && ['success', 'error', 'warning', 'info'].includes(item.category) ? item.category : 'info',
          message: item.message,
        })));
    }).catch(() => {}).finally(() => clearTimeout(timer));
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const displayDate = /^\d{4}-\d{2}-\d{2}$/.test(demo.fields.date)
    ? (en ? formatIsoDate('en', demo.fields.date) : demo.fields.date.split('-').reverse().map(Number).join('.')) : demo.fields.date;
  const displayTime = [demo.fields.start_time, demo.fields.end_time].filter(Boolean)
    .map(time => time.replace(/^(\d{1,2}):(\d{2})(?::\d{2})?$/, en ? '$1:$2' : '$1.$2')).join('–');
  const format = (prefix: string, suffix = '', template = '') => {
    const field = textarea.current;
    if (!field) return;
    const selected = field.value.slice(field.selectionStart, field.selectionEnd);
    field.setRangeText(template || (prefix === '- ' || prefix === '> ' ? (selected || field.value.slice(field.selectionStart)).split('\n').map(line => prefix + line).join('\n') : prefix + selected + suffix),
      field.selectionStart, (prefix === '- ' || prefix === '> ') && !selected ? field.value.length : field.selectionEnd, 'end');
    setDescription(field.value);
    field.focus();
  };
  const input = (name: keyof SuggestionDemo['fields'], label: string, help?: string, placeholder?: string) =>
    <div className="suggest-change-field"><label htmlFor={name}>{label}</label>
      <input id={name} name={name} type="text" defaultValue={demo.fields[name]} placeholder={placeholder} aria-describedby={help ? `${name}-help` : undefined} />
      {help && <p className="suggest-change-help" id={`${name}-help`}>{help}</p>}
    </div>;
  return <article className="public-page-shell information-page suggest-change-page" aria-labelledby="suggest-change-title">
    <header className="public-page-header"><div className="public-page-header__content">
      <h1 className="public-page-header__title" id="suggest-change-title">{en ? c.title : suggestionTitle}</h1>
      <p className="public-page-header__description">{en ? c.lead : suggestionLead}</p>
    </div></header>
    <SuggestionNoticeBanner locale={locale} />
    {notices.map((notice, index) => <div key={index} className={`flash-message flash-message--inline flash-${notice.category}`}
      role={notice.category === 'error' ? 'alert' : 'status'}><span className="flash-text">{notice.message}</span></div>)}
    <section className="public-prose-card suggest-change-summary">
      <h2>{t('Mielenosoitus, jota olet päivittämässä', c.summary)}</h2><p>{demo.fields.title}</p>
      <p>{[displayDate, displayTime, demo.fields.city].filter(Boolean).join(' · ')}</p>
      <p>{t('Ylläpito käy ehdotuksen läpi ennen kuin muutos näkyy kaikille.', c.review)}</p>
    </section>
    <form method="post" action={`/suggest_change/${demo.id}`} id="suggestForm" className="public-prose-card suggest-change-form">
      <fieldset><legend>{t('Perustiedot', c.basics)}</legend><p>{t('Tarkista otsikko, päivä ja kellonajat.', c.basicsLead)}</p>
        <div className="suggest-change-grid">
          {input('title', t('Otsikko', c.fTitle), t('Esimerkiksi tapahtuman virallinen nimi.', c.fTitleHelp))}
          {input('date', t('Päivämäärä', c.fDate), t('Muoto: vvvv-kk-pp', c.fDateHelp), t('vvvv-kk-pp', c.fDatePh))}
          {input('start_time', t('Alkamisaika', c.fStart), t('Esimerkiksi 14:00', c.fStartHelp), '14:00')}
          {input('end_time', t('Päättymisaika', c.fEnd), t('Valinnainen, jos tapahtuman loppuaika tiedetään.', c.fEndHelp), '15:30')}
        </div>
      </fieldset>
      <fieldset><legend>{t('Paikka ja linkit', c.place)}</legend><p>{t('Kerro, missä tapahtuma järjestetään ja mistä löytyy lisätietoa.', c.placeLead)}</p>
        <div className="suggest-change-grid">
          {input('city', t('Kaupunki', c.fCity))}{input('address', t('Osoite', c.fAddress), t('Voit kirjoittaa esimerkiksi torin, puiston tai kokoontumispaikan osoitteen.', c.fAddressHelp))}
          {input('facebook', t('Facebook-tapahtuman URL', c.fFacebook), t('Valinnainen linkki tapahtumasivulle tai lisätietoihin.', c.fFacebookHelp), 'https://facebook.com/events/...')}
        </div>
      </fieldset>
      <fieldset><legend>{t('Reitti ja aihetunnisteet', c.routeTags)}</legend>
        <ListEditor name="route" locale={locale} label={t('Reitti (marsseille)', c.route)} initial={demo.fields.route} placeholder={t('Kirjoita reittipiste ja paina Enter', c.routePh)}
          help={t('Lisää marssin pysähdykset tai kadut oikeassa järjestyksessä. Sama katu voi esiintyä useamman kerran.', c.routeHelp)} />
        <ListEditor name="tags" locale={locale} label={t('Aihetunnisteet', c.tags)} initial={demo.fields.tags} placeholder={t('Kirjoita tagi ja paina Enter', c.tagsPh)}
          help={t('Kirjoita aiheet ilman #-merkkiä. Jos lisäät sen, poistamme sen automaattisesti.', c.tagsHelp)} />
      </fieldset>
      <fieldset><legend>{t('Järjestäjät', c.organizers)}</legend><p>{t('Kerro, kuka tai ketkä mielenosoituksen järjestävät.', c.organizersLead)}</p>
        {demo.organizersCurrent !== undefined && <p className="suggest-change-current"><strong>{t('Nykyiset järjestäjät:', c.current)}</strong> {demo.organizersCurrent}</p>}
        <ListEditor name="organizers" locale={locale} label={t('Järjestäjät', c.organizers)} initial={demo.fields.organizers} placeholder={t('Kirjoita järjestäjä ja paina Enter', c.organizersPh)}
          help={t('Kirjoita järjestäjän nimi. Halutessasi lisää sähköposti tai kotisivu sulkuihin: Yhdistys (yhdistys@example.fi, https://yhdistys.fi).', c.organizersHelp)} />
      </fieldset>
      <fieldset><legend>{t('Kuvaus', c.description)}</legend><p>{t('Kirjoita tavallisena tekstinä. HTML-koodia ei tarvitse eikä pidä käyttää.', c.descriptionLead)}</p>
        <div className="suggest-change-field"><label htmlFor="description-markdown">{t('Kuvausteksti', c.descriptionLabel)}</label>
          <div className="detail-actions suggest-change-toolbar" role="group" aria-label={t('Kuvausteksti', c.descriptionLabel)}>
            <button className="detail-button" type="button" onClick={() => format('**', '**')}>{t('Lihavointi', c.bold)}</button>
            <button className="detail-button" type="button" onClick={() => format('*', '*')}>{t('Kursiivi', c.italic)}</button>
            <button className="detail-button" type="button" onClick={() => format('- ')}>{t('Lista', c.list)}</button>
            <button className="detail-button" type="button" onClick={() => format('> ')}>{t('Nosto', c.quote)}</button>
            <button className="detail-button" type="button" onClick={() => format('', '', t('[linkin teksti](https://example.com)', c.linkText))}>{t('Linkki', c.link)}</button>
          </div>
          <textarea ref={textarea} id="description-markdown" name="description_markdown" rows={10} value={description}
            placeholder={t('Kerro esimerkiksi, kenelle tapahtuma on tarkoitettu, mikä on teema, mistä kulkue lähtee ja mitä osallistujien kannattaa tietää.', c.descriptionPh)}
            onChange={event => setDescription(event.target.value)} aria-describedby="description-help" />
          <p id="description-help" className="suggest-change-help">{t('Voit kirjoittaa pelkkää tavallista tekstiä. Halutessasi voit käyttää myös yksinkertaista muotoilua, kuten **lihavointia**, listoja ja linkkejä.', c.descriptionHelp)}</p>
        </div>
        <MarkdownPreview value={description} locale={locale} />
      </fieldset>
      <fieldset><legend>{t('Viesti ylläpidolle', c.message)}</legend><p>{t('Tähän voit kertoa taustatietoa muutoksesta.', c.messageLead)}</p>
        <div className="suggest-change-field"><label htmlFor="reporter_comment">{t('Miksi tämä muutos olisi hyvä tehdä?', c.whyLabel)}</label>
          <textarea id="reporter_comment" name="reporter_comment" rows={4} placeholder={t('Esimerkiksi: aika on muuttunut, osoite tarkentui tai kuvaus kaipaa lisätietoja.', c.whyPh)} aria-describedby="comment-help" />
          <p id="comment-help" className="suggest-change-help">{t('Valinnainen, mutta usein hyödyllinen ylläpidolle.', c.whyHelp)}</p>
        </div>
      </fieldset>
      <fieldset><legend>{t('Yhteystiedot', c.contact)}</legend><p>{t('Voit jättää sähköpostiosoitteesi, jos haluat, että voimme kysyä tarkennuksia.', c.contactLead)}</p>
        <div className="suggest-change-field"><label htmlFor="reporter_email">{t('Sähköpostiosoitteesi', c.emailLabel)}</label>
          <input type="email" id="reporter_email" name="reporter_email" placeholder={locale === 'en' ? 'name@example.com' : 'email@example.com'} aria-describedby="email-help" />
          <p id="email-help" className="suggest-change-help">{t('Valinnainen. Käytämme tätä vain ehdotukseen liittyvään viestintään.', c.emailHelp)}</p>
        </div>
      </fieldset>
      <div className="detail-actions suggest-change-actions">
        <button className="detail-button detail-button--primary" type="submit">{t('Lähetä ehdotus', c.submit)}</button>
        <button className="detail-button detail-button--danger" type="submit" form="suggest-change-cancel" formNoValidate>{t('Peruuta', c.cancel)}</button>
      </div>
    </form>
    <form id="suggest-change-cancel" method="get" action={`/demonstration/${demo.id}`} />
  </article>;
}
