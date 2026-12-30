import { useEffect, useState } from 'react';
import { contactCopyFor, contactNoticeFromSearch, contactPath, type ContactNotice } from './contact-route';
import type { SessionSummary } from './session';
import { useLocale } from './locale';
import './information/information.css';
import './contact/contact.css';

const supportEmail = 'tuki@mielenosoitukset.fi';
// The first value is what the server receives; only the label is translated.
const subjects = [['Tuki', 'Tukipyyntö'], ['Yleinen kysymys', 'Yleinen kysymys'], ['Palautetta', 'Palautetta'], ['Muu', 'Muu']];
const subjectsEn = [['Tuki', 'Support request'], ['Yleinen kysymys', 'General question'], ['Palautetta', 'Feedback'], ['Muu', 'Other']];

const copy = {
  fi: {
    details: 'Yhteystiedot', email: 'Sähköposti', form: 'Yhteydenottolomake', formHint: 'Lähetä viesti suoraan',
    formTitle: 'Ota yhteyttä lomakkeen kautta', fill: 'Täytä alla oleva lomake ja lähetä, niin olemme sinuun yhteydessä.',
    website: 'Verkkosivusto', name: 'Nimi', namePh: 'Kirjoita nimesi', emailPh: 'Kirjoita sähköpostisi',
    subject: 'Aihe', choose: 'Valitse aihe', message: 'Viesti', messagePh: 'Kirjoita viestisi tähän', send: 'Lähetä',
    disabled: 'Yhteydenottolomake on tilapäisesti poissa käytöstä. Voit lähettää sähköpostia tukeen: ',
    failed: 'Lomaketta ei voitu ladata. Voit lähettää sähköpostia tukeen: ',
  },
  en: {
    details: 'Contact details', email: 'Email', form: 'Contact form', formHint: 'Send a message directly',
    formTitle: 'Contact us with the form', fill: 'Fill in the form below and send it, and we will get back to you.',
    website: 'Website', name: 'Name', namePh: 'Enter your name', emailPh: 'Enter your email',
    subject: 'Subject', choose: 'Choose a subject', message: 'Message', messagePh: 'Write your message here', send: 'Send',
    disabled: 'The contact form is temporarily unavailable. You can send an email to support: ',
    failed: 'The form could not be loaded. You can send an email to support: ',
  },
};

/** The contact page. The form posts to Flask, which validates the one-time token and sends the message. */
export default function ContactScreen({ session }: { session: SessionSummary }) {
  const locale = useLocale();
  const contactCopy = contactCopyFor(locale);
  const t = copy[locale === 'en' ? 'en' : 'fi'];
  const form = session.contactForm;
  // Read after hydration so the server-rendered and first client render match.
  const [notice, setNotice] = useState<ContactNotice | null>(null);
  useEffect(() => setNotice(contactNoticeFromSearch(window.location.search, locale)), [locale]);
  const limits = form?.limits ?? { nameMax: 120, emailMax: 254, messageMin: 10, messageMax: 5000 };
  return <article className="public-page-shell information-page contact-page" aria-labelledby="contact-title">
    <header className="public-page-header">
      <div className="public-page-header__content">
        <h1 className="public-page-header__title" id="contact-title">{contactCopy.title}</h1>
        <p className="public-page-header__description">{contactCopy.description}</p>
      </div>
    </header>
    <div className="public-content-stack">
      {notice ? <div className={`flash-message flash-message--inline flash-${notice.category}`}
        role={notice.category === 'success' ? 'status' : 'alert'}><span className="flash-text">{notice.message}</span></div> : null}
      {form?.messages.map(({ category, message }, index) =>
        <div key={index} className={`flash-message flash-message--inline flash-${category}`}
          role={category === 'error' || category === 'danger' ? 'alert' : 'status'}>
          <span className="flash-text">{message}</span>
        </div>)}

      <section className="public-prose-card" aria-labelledby="contact-options-title">
        <h2 id="contact-options-title">{t.details}</h2>
        <div className="contact-options">
          <a className="contact-option" href={`mailto:${supportEmail}`}>
            <i className="fa-solid fa-envelope" aria-hidden="true" />
            <span><strong>{t.email}</strong>{supportEmail}</span>
          </a>
          {form?.enabled && form.csrfToken ? <a className="contact-option" href="#contact-form-section">
            <i className="fa-solid fa-comment" aria-hidden="true" />
            <span><strong>{t.form}</strong>{t.formHint}</span>
          </a> : null}
        </div>
      </section>

      <section id="contact-form-section" className="public-prose-card" aria-labelledby="contact-form-title">
        <h2 id="contact-form-title">{t.formTitle}</h2>
        {form?.enabled && form.csrfToken ? <>
          <p>{t.fill}</p>
          <form id="contact-form" className="contact-form" action={contactPath} method="post">
            <input type="hidden" name="csrf_token" value={form.csrfToken} />
            <div hidden aria-hidden="true">
              <label htmlFor="website">{t.website}</label>
              <input type="text" id="website" name="website" tabIndex={-1} autoComplete="off" />
            </div>
            <label htmlFor="name">{t.name}</label>
            <input type="text" id="name" name="name" required maxLength={limits.nameMax} autoComplete="name" placeholder={t.namePh} />
            <label htmlFor="email">{t.email}</label>
            <input type="email" id="email" name="email" required maxLength={limits.emailMax} autoComplete="email" placeholder={t.emailPh} />
            <label htmlFor="subject">{t.subject}</label>
            <select id="subject" name="subject" required defaultValue="">
              <option value="" disabled>{t.choose}</option>
              {(locale === 'en' ? subjectsEn : subjects).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
            <label htmlFor="message">{t.message}</label>
            <textarea id="message" name="message" rows={6} required minLength={limits.messageMin} maxLength={limits.messageMax}
              placeholder={t.messagePh} />
            <button type="submit" className="detail-button detail-button--primary">{t.send}</button>
          </form>
        </> : <p className="contact-unavailable">{form && !form.enabled
          ? t.disabled
          : t.failed}
          <a href={`mailto:${supportEmail}`}>{supportEmail}</a></p>}
      </section>
    </div>
  </article>;
}
