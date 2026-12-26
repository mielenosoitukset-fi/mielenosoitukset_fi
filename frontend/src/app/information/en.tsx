/** English copy of the public information pages. The Finnish components switch to these when the locale is English. */
import type { SessionSummary } from '../session';
import { informationPages } from '../information';
import { guideCaptionBase, guideVideoBase, guideVideoGroupsEn } from './guide-videos';

export function AboutContentEn({ campaign = false }: { campaign?: boolean }) {
  const facts = [
    { value: '2024', label: 'Founded' },
    { value: 'Independent', label: 'Not affiliated with parties or organizations' },
    { value: 'Run by volunteers', label: 'Non-profit' },
  ];
  return <>
    <dl className="about-facts">
      {facts.map(fact => <div key={fact.value} className="about-fact">
        <dt>{fact.label}</dt>
        <dd>{fact.value}</dd>
      </div>)}
    </dl>

    {campaign && <section className="about-campaign" aria-labelledby="about-campaign-title">
      <i className="fa-solid fa-bullhorn about-campaign__icon" aria-hidden="true" />
      <div>
        <h2 id="about-campaign-title">Join the national campaign</h2>
        <p>Help spread the word about Mielenosoitukset.fi all over Finland. Fund the campaign, share marketing materials, volunteer or share information on social media.</p>
        <div className="detail-actions">
          <a className="detail-button detail-button--primary" href="/kampanja/">See the campaign</a>
          <a className="detail-button" href="/kampanja/#vapaaehtoiseksi">Become a volunteer</a>
        </div>
      </div>
    </section>}

    <div className="about-grid">
      <div className="about-main">
        <section className="public-prose-card" aria-labelledby="about-what-title">
          <h2 id="about-what-title">What is Mielenosoitukset.fi?</h2>
          <p>Mielenosoitukset.fi is a site that brings together all demonstrations and public events held in Finland. Our goal is to offer a comprehensive and up-to-date source where you can follow upcoming events and submit your own demonstration easily and quickly.</p>
          <p>Our site is an independent platform that offers an open and neutral place for all demonstrations and protests. We aim to help people find information, take an active part in public events and promote free expression.</p>
          <div className="detail-actions"><a className="detail-button detail-button--primary" href="/demonstrations">Browse demonstrations</a></div>
        </section>
        <section className="public-prose-card" aria-labelledby="about-submit-title">
          <h2 id="about-submit-title">How do I submit a demonstration?</h2>
          <p>Noticed that a demonstration is not on the site yet? You can submit it yourself. Fill in the <a href="/submit">submission form</a> and make sure all the details are correct and up to date. The demonstration appears on the site right after it is approved.</p>
          <div className="about-questions">
            <div>
              <h3>Can I submit a demonstration that someone else is organizing?</h3>
              <p>Of course! We encourage everyone to submit demonstrations so that the site stays as comprehensive and up to date as possible.</p>
            </div>
            <div>
              <h3>How long does approval take?</h3>
              <p>Approval usually takes from about one hour to 48 hours. Do not worry if it takes longer. If a submission needs to be handled quickly, you can contact us.</p>
            </div>
          </div>
          <div className="detail-actions">
            <a className="detail-button detail-button--primary" href="/submit">Submit a demonstration</a>
            <a className="detail-button" href="/ohjeet">Guides for organizers</a>
          </div>
        </section>
      </div>

      <aside className="about-side" aria-label="Administration and contact details">
        <section className="public-prose-card" aria-labelledby="about-who-title">
          <h2 id="about-who-title">Who runs the site?</h2>
          <p>Volunteers run Mielenosoitukset.fi as an independent project. We are not affiliated with any political party or organization. We aim to offer a neutral platform that supports diverse and free expression for everyone.</p>
          <h3>How is the platform funded?</h3>
          <p>Mielenosoitukset.fi is run as a non-profit and independent project. The infrastructure costs of the platform, such as server rental and the domain name, are funded by support from private individuals.</p>
          <h3>Privacy and cookies</h3>
          <p>You can find more information about the use of cookies and the processing of personal data in the <a href="/privacy">privacy notice</a>.</p>
        </section>
        <section className="public-prose-card" aria-labelledby="about-contact-title">
          <h2 id="about-contact-title">Contact details</h2>
          <p>If you have questions or suggestions, you can contact the moderators.</p>
          <div className="contact-options contact-options--stacked">
            <a className="contact-option" href="mailto:tuki@mielenosoitukset.fi">
              <i className="fa-solid fa-envelope" aria-hidden="true" />
              <span><strong>Email</strong>tuki@mielenosoitukset.fi</span>
            </a>
            <a className="contact-option" href="/contact">
              <i className="fa-solid fa-comment" aria-hidden="true" />
              <span><strong>Contact form</strong>Send a message directly</span>
            </a>
          </div>
        </section>
      </aside>
    </div>
  </>;
}

export function GuideVideosEn() {
  return (
    <section className="guide-section" id="videoohjeet">
      <div className="guide-section-heading">
        <div>
          <p className="guide-kicker">Video guides</p>
          <h2>See how it is done</h2>
          <p>The videos were made with practice data, so no real people appear in them. Captions are on. You do not need to sign in to watch them. The videos and captions are in Finnish.</p>
        </div>
      </div>
      {guideVideoGroupsEn.map(group => (
        <div className="guide-video-group" id={`video-${group.key}`} key={group.key}>
          <h3>{group.title}</h3>
          <p className="guide-video-intro">{group.intro}</p>
          <div className="guide-video-grid">
            {group.videos.map(video => (
              <article className="guide-video-card" key={video.id}>
                <video controls preload="metadata" playsInline aria-label={video.title}>
                  <source src={`${guideVideoBase}/${video.id}.mp4`} type="video/mp4" />
                  <track default kind="captions" srcLang="fi" label="Finnish" src={`${guideCaptionBase}/${video.id}.fi.vtt`} />
                </video>
                <h4>{video.title}</h4>
                <p>{video.summary} <span className="guide-video-length">{video.minutes} min</span></p>
              </article>
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}

export function GuidesContentEn() {
  return (
    <div className="guide-page">
      <header className="guide-hero">
        <div className="guide-hero-content">
          <h1>Clear instructions for every organizer</h1>
          <p className="guide-lead">
            Submit your event successfully, choose an image that works and find help quickly.
            Start below or jump straight to the guide you need.
          </p>
          <div className="guide-hero-actions">
            <a className="guide-button guide-button-primary" href="/submit">
              <i className="fas fa-bullhorn" aria-hidden="true" />
              Submit a demonstration
            </a>
            <a className="guide-button guide-button-secondary" href="#videoohjeet">
              Watch the video guides
              <i className="fas fa-play" aria-hidden="true" />
            </a>
            <a className="guide-button guide-button-secondary" href="#submit-checklist">
              See the checklist
              <i className="fas fa-arrow-down" aria-hidden="true" />
            </a>
          </div>
        </div>
        <div className="guide-hero-summary" aria-label="The main steps of the guide">
          <p className="guide-summary-title">A successful submission in three steps</p>
          <ol>
            <li><span>1</span><div><strong>Check the basic details</strong><small>Name, time, place and contact details</small></div></li>
            <li><span>2</span><div><strong>Add a clear image</strong><small>We recommend at least 1200 × 675 px</small></div></li>
            <li><span>3</span><div><strong>Send it and watch your email</strong><small>We will contact you if we need more information</small></div></li>
          </ol>
        </div>
      </header>

      <div className="guide-layout">
        <aside className="guide-sidebar">
          <nav className="guide-nav" aria-label="Guide page contents">
            <p>Contents</p>
            <a href="#videoohjeet"><i className="fas fa-video" aria-hidden="true" /> Video guides</a>
            <a href="#getting-started"><i className="fas fa-play-circle" aria-hidden="true" /> Start here</a>
            <a href="#submit-checklist"><i className="fas fa-check-circle" aria-hidden="true" /> Checklist</a>
            <a href="#submit-help"><i className="fas fa-life-ring" aria-hidden="true" /> If sending fails</a>
            <a href="#image-guide"><i className="fas fa-image" aria-hidden="true" /> Event image</a>
            <a href="#org-help"><i className="fas fa-users" aria-hidden="true" /> Organization accounts</a>
            <a href="#faq"><i className="fas fa-question-circle" aria-hidden="true" /> Frequently asked questions</a>
          </nav>
          <div className="guide-support-card">
            <i className="fas fa-headset" aria-hidden="true" />
            <strong>Need help?</strong>
            <p>Tell us the name, date and city of the event and we can get started quickly.</p>
            <a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>
          </div>
        </aside>

        <div className="guide-content">
          <GuideVideosEn />

          <section className="guide-section" id="getting-started">
            <div className="guide-section-heading">
              <span className="guide-section-number">01</span>
              <div>
                <p className="guide-kicker">Start here</p>
                <h2>How to submit a demonstration</h2>
                <p>You can submit without a user account. Set aside a few minutes and have the basic details of the event ready.</p>
              </div>
            </div>

            <ol className="guide-steps">
              <li>
                <span className="guide-step-number">1</span>
                <div>
                  <h3>Open the submission form</h3>
                  <p>Go to the <a href="/submit">submission form</a> and fill in the name of the event, the time and the meeting place.</p>
                </div>
              </li>
              <li>
                <span className="guide-step-number">2</span>
                <div>
                  <h3>Give the essential details</h3>
                  <p>Write a short description of the goal and the practical arrangements. Add a working email address for contact.</p>
                </div>
              </li>
              <li>
                <span className="guide-step-number">3</span>
                <div>
                  <h3>Send the submission</h3>
                  <p>Check the details once more and send. The moderators review the submission, and if needed you will get follow-up questions by email.</p>
                </div>
              </li>
            </ol>

            <div className="guide-note guide-note-blue">
              <i className="fas fa-info-circle" aria-hidden="true" />
              <div>
                <strong>The submission does not have to be perfect.</strong>
                <p>You can send us corrections or additional information later. The most important thing is that the time, place and contact details of the event are correct.</p>
                <p>If you need help with translation, contact us: <a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>.</p>
              </div>
            </div>
          </section>

          <section className="guide-section" id="submit-checklist">
            <div className="guide-section-heading">
              <span className="guide-section-number">02</span>
              <div>
                <p className="guide-kicker">Before sending</p>
                <h2>Quick checklist</h2>
                <p>Go through these before you press the Send button. This way the submission can be handled faster.</p>
              </div>
            </div>

            <ul className="guide-checklist">
              <li><i className="fas fa-check" aria-hidden="true" /><div><strong>A clear name</strong><span>The name tells right away what the event is about.</span></div></li>
              <li><i className="fas fa-check" aria-hidden="true" /><div><strong>The right date and time</strong><span>The date, start time and city have been checked.</span></div></li>
              <li><i className="fas fa-check" aria-hidden="true" /><div><strong>An exact meeting place</strong><span>An address or an easily recognized spot has been given.</span></div></li>
              <li><i className="fas fa-check" aria-hidden="true" /><div><strong>A concise description</strong><span>The goal, the target group and the important practical details are in the description.</span></div></li>
              <li><i className="fas fa-check" aria-hidden="true" /><div><strong>A working email address</strong><span>The moderators can reach you if something needs clarifying.</span></div></li>
              <li><i className="fas fa-check" aria-hidden="true" /><div><strong>A usable image</strong><span>The image is large enough and the important content is in the middle.</span></div></li>
            </ul>
          </section>

          <section className="guide-section" id="submit-help">
            <div className="guide-section-heading">
              <span className="guide-section-number">03</span>
              <div>
                <p className="guide-kicker">Troubleshooting</p>
                <h2>If sending the submission does not go through right away</h2>
                <p>Most sending problems are solved by checking the message on the form and trying again calmly.</p>
              </div>
            </div>

            <div className="guide-note guide-note-orange">
              <i className="fas fa-exclamation-triangle" aria-hidden="true" />
              <div>
                <strong>A message about a similar event does not necessarily mean an error.</strong>
                <p>Read the message carefully and try again if needed, if you are sure that it is a different event.</p>
              </div>
            </div>

            <div className="guide-troubleshooting">
              <article>
                <span>1</span>
                <div><h3>Read the error message to the end</h3><p>The message usually tells you whether some information is missing or whether a possible duplicate submission was found.</p></div>
              </article>
              <article>
                <span>2</span>
                <div><h3>Check for a possible duplicate</h3><p>Compare the name, date, city and address. If it is a different event, confirm and send again.</p></div>
              </article>
              <article>
                <span>3</span>
                <div><h3>Try again in the same browser</h3><p>Wait a moment and do not open the same form in several tabs at once.</p></div>
              </article>
              <article>
                <span>4</span>
                <div><h3>Check your email</h3><p>See whether a confirmation arrived, and make sure there is no typo in your email address.</p></div>
              </article>
            </div>

            <div className="guide-support-wide">
              <div>
                <p className="guide-kicker">If the problem continues</p>
                <h3>Send us this information</h3>
                <p>The name of the event, the city, the date and any error message. A screenshot helps a lot.</p>
              </div>
              <a className="guide-button guide-button-primary" href="mailto:tuki@mielenosoitukset.fi">
                <i className="fas fa-envelope" aria-hidden="true" />
                Contact support
              </a>
            </div>
          </section>

          <section className="guide-section" id="image-guide">
            <div className="guide-section-heading">
              <span className="guide-section-number">04</span>
              <div>
                <p className="guide-kicker">Images</p>
                <h2>An event image that works</h2>
                <p>A good landscape image looks sharp on the event page and survives cropping in smaller cards too.</p>
              </div>
            </div>

            <div className="guide-image-spec" id="image-spec">
              <div className="guide-ratio-preview" aria-hidden="true">
                <div className="guide-safe-area">
                  <i className="fas fa-image" />
                  <strong>Keep the important content here</strong>
                  <span>16:9</span>
                </div>
              </div>
              <div>
                <p className="guide-kicker">Recommendation</p>
                <h3>Recommended size: at least 1200 × 675 pixels</h3>
                <p>1600 × 900 or larger works very well. An image smaller than 800 × 450 pixels is usually not enough for a sharp full-width display.</p>
                <p>A link preview (for example on social media or in a messaging app) may crop the picture to about 1.91:1, which cuts a little from the top and the bottom. Keep important content away from those edges.</p>
                <ul className="guide-compact-list">
                  <li><i className="fas fa-check" aria-hidden="true" /> PNG, JPG and WebP are fine</li>
                  <li><i className="fas fa-check" aria-hidden="true" /> Leave a little empty space around the edges</li>
                  <li><i className="fas fa-check" aria-hidden="true" /> Use little text and strong contrast</li>
                </ul>
              </div>
            </div>

            <h3 className="guide-subheading" id="image-usage">Where is the image shown?</h3>
            <div className="guide-feature-grid">
              <article><i className="fas fa-th-large" aria-hidden="true" /><h3>Front page cards</h3><p>Your own event image is shown first in the cards. The image may be cropped to the shape of the card.</p></article>
              <article><i className="fas fa-mobile-alt" aria-hidden="true" /><h3>Mobile list</h3><p>Keep people, words and logos in the middle so that they do not fall outside the crop.</p></article>
              <article><i className="fas fa-window-maximize" aria-hidden="true" /><h3>Event page</h3><p>The image is shown in a wide gallery. Very small images are not stretched into a blur.</p></article>
              <article><i className="fas fa-share-alt" aria-hidden="true" /><h3>Shared links</h3><p>Your own picture is also shown in link previews. Without one, an automatically made preview picture is used.</p></article>
            </div>

            <div className="guide-note guide-note-blue" id="auto-preview">
              <i className="fas fa-magic" aria-hidden="true" />
              <div>
                <strong>If you do not add your own image, we create an automatic one.</strong>
                <p>It shows the name, location, time and the main tags of the event. You can replace it later with your own cover image.</p>
              </div>
            </div>
          </section>

          <section className="guide-section" id="org-help">
            <div className="guide-section-heading">
              <span className="guide-section-number">05</span>
              <div>
                <p className="guide-kicker">Organizations and groups</p>
                <h2>Organization accounts</h2>
                <p>An organization, network or other group can get its own profile and manage events in the name of the organization.</p>
              </div>
            </div>

            <div className="guide-org-grid">
              <div>
                <h3>Fill in the form</h3>
                <ul className="guide-compact-list">
                  <li><i className="fas fa-check" aria-hidden="true" /> the name and public email address of the organization</li>
                  <li><i className="fas fa-check" aria-hidden="true" /> website and social media channels</li>
                  <li><i className="fas fa-check" aria-hidden="true" /> a short description of the activities</li>
                  <li><i className="fas fa-check" aria-hidden="true" /> how the account is managed</li>
                </ul>
              </div>
              <div className="guide-org-process">
                <h3>What happens next?</h3>
                <ol>
                  <li><span>1</span><p>You fill in the form. You do not need to sign in.</p></li>
                  <li><span>2</span><p>We check that the organization is behind the application.</p></li>
                  <li><span>3</span><p>When the application is approved, we send an invitation to start using the account.</p></li>
                </ol>
              </div>
            </div>
            <a className="guide-button guide-button-primary" href="/organisaatiot/hae">
              <i className="fas fa-users" aria-hidden="true" />
              Apply for an organization account
            </a>
          </section>

          <section className="guide-section" id="faq">
            <div className="guide-section-heading">
              <span className="guide-section-number">06</span>
              <div>
                <p className="guide-kicker">Frequently asked questions</p>
                <h2>Quick answers</h2>
              </div>
            </div>

            <div className="guide-faq">
              <details>
                <summary>The image does not show up right away. What should I do?<i className="fas fa-plus" aria-hidden="true" /></summary>
                <p>The automatic image appears when the event is approved. If the image is still missing after that, contact support.</p>
              </details>
              <details>
                <summary>Can I use a portrait image?<i className="fas fa-plus" aria-hidden="true" /></summary>
                <p>You can, but we recommend a 16:9 landscape image. A portrait image may have a softened background at its edges on the event page, and in the cards it may be cropped from the middle.</p>
              </details>
              <details>
                <summary>What is the automatic preview image?<i className="fas fa-plus" aria-hidden="true" /></summary>
                <p>It is a separate preview image created automatically from the details of the event. It is used in link previews when the event has no picture of its own.</p>
              </details>
              <details>
                <summary>How do I know whether my submission went through?<i className="fas fa-plus" aria-hidden="true" /></summary>
                <p>Check your email. If you did not get a message or you are unsure, send support the name, date and city of the event.</p>
              </details>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

export function TermsContentEn() {
  return <>
    <p className="public-prose-card"><em>This is an unofficial English translation. If it differs from the Finnish terms of use, the Finnish version applies.</em></p>
    <section className="public-prose-card" aria-labelledby="terms-general">
      <h2 id="terms-general">General terms</h2>
      <p>
        All demonstrations published on the site must comply with the laws and regulations of Finland. Demonstrations submitted to our site must not contain discrimination, hate speech, incitement to violence or other inappropriate content.
      </p>
      <p>
        We reserve the right not to publish a demonstration submitted to our site if we consider that it does not meet the conditions above or the other principles of the site. We will tell the submitter the reason for a rejection.
      </p>
      <p>
        We do not publish far-right demonstrations or demonstrations that have any far-right connections. These include in particular demonstrations that, judging by their content, aim, symbols, or the publicly known activity of the submitter or organizer, promote any of the following:
      </p>
      <ul>
        <li>racism, fascism, Nazism or another far-right or similar ideology that places groups of people in an unequal position because of origin, skin colour, nationality, religion, sex, sexual orientation or another similar reason;</li>
        <li>ethnic, religious or other group hatred, or hate speech that demeans a group of people;</li>
        <li>violence or its glorification, or the activity of an organization banned or dissolved by a court;</li>
        <li>Nazi or other symbols, emblems or greetings that stand for hatred, violence or the subjugation of groups of people.</li>
      </ul>
      <p>
        We assess each case separately and in proportion. The purpose is to protect people's fundamental rights and the safety of the service, not to restrict ordinary political debate. A single opinion, for example on immigration or asylum policy, is not in itself a reason not to publish. The assessment uses only publicly available information and information given by the submitter. We give reasons for a rejection, and the decision can be appealed as described below.
      </p>
      <p>
        The information and content of our site may not be used for commercial purposes without separate written permission.
      </p>
    </section>

    <section className="public-prose-card" aria-labelledby="terms-appeal">
      <h2 id="terms-appeal">Appeal process</h2>
      <p>
        If your demonstration is not published and you think the decision is wrong, you can appeal it as follows:
      </p>
      <ol>
        <li>
          Send your appeal by email to{' '}
          <a href="mailto:hallinto@mielenosoitukset.fi">hallinto@mielenosoitukset.fi</a>.
        </li>
        <li>We will handle your appeal within 30 days of receiving it.</li>
        <li>You will receive a written final decision on your appeal by email. No further appeal can be made against this decision.</li>
      </ol>
    </section>

    <section className="public-prose-card" aria-labelledby="terms-liability">
      <h2 id="terms-liability">Limitation of liability</h2>
      <p>
        We are not responsible for possible errors or omissions in the information on the site, or for any damage that incorrect information may cause. We are also not responsible for problems caused by technical faults, downtime or other malfunctions of the service.
      </p>
    </section>

    <section className="public-prose-card" aria-labelledby="terms-changes">
      <h2 id="terms-changes">Changes to the terms of use</h2>
      <p>
        We reserve the right to update these terms of use when necessary. It is the users' responsibility to read the terms regularly. We will announce material changes clearly on our site.
      </p>
      <p><strong>By using our site you accept these terms.</strong></p>
    </section>
  </>;
}

export function TranslationContentEn({ session }: { session: SessionSummary }) {
  const join = session.translationJoin;
  const email = 'kaannoshanke@mielenosoitukset.fi';
  const loginUrl = '/users/auth/login?next=' + encodeURIComponent(informationPages.translations.path);
  return <>
    <section className="public-prose-card">
      <h2>Help us make the site multilingual</h2>
      <p>In the first phase we translate the user interface, the help texts and other static content of the site. After that we will build a system that lets the demonstrations and events submitted by users be translated into several languages too.</p>
      <p>This work is done together with volunteers. Join us.</p>
      <div className="information-actions">
        {join?.joined ? <strong>You are part of the translation work</strong>
          : session.authenticated && join?.csrfToken ? <form method="post" action="/upcoming/translations/join">
              <input type="hidden" name="csrf_token" value={join.csrfToken} />
              <button type="submit" className="button button-primary">Join as a translator</button>
            </form>
          : session.authenticated ? <a href={informationPages.translations.path}>Reload the page to join</a>
          : <a href={loginUrl} className="button button-primary">Sign in to join</a>}
      </div>
    </section>
    <section className="public-prose-card">
      <h2>What is the translation project about?</h2>
      <p>The goal of the translation project is to make Mielenosoitukset.fi a fully multilingual site. At the moment we focus on translating the interface, buttons, guides and other general content.</p>
      <p>When this phase is done, the next step is to build a translation system for the details of demonstrations and events. This way foreign-language and multilingual communities can also submit and find demonstrations in their own language.</p>
    </section>
    <section className="public-prose-card">
      <h2>Translation project working group</h2>
      <p>The translation work is coordinated by a working group of volunteers, which meets regularly to plan and advance the project. Anyone who wants to help build a multilingual society can join the group.</p>
      <h3>Technical implementation</h3>
      <p>The translation system of the site has already been built. All texts can be shown automatically in different languages once the translations have been added. Next we will develop a way to translate the demonstration details submitted by users safely and reliably.</p>
      <h3>How can I help?</h3>
      <p>You can help by taking part in the translation work, offering proofreading or helping with testing. Developers, language activists and students are also warmly welcome!</p>
      <p>Contact us at <a href={`mailto:${email}`}>{email}</a>.</p>
    </section>
  </>;
}

export function PrivacyContentEn() {
  return <>
    <p className="public-prose-card"><em>This is an unofficial English translation. If it differs from the Finnish privacy notice, the Finnish version applies.</em></p>
    <section className="public-prose-card">
      <h2>In brief</h2>
      <ul>
        <li>We collect only the data needed to run the service.</li>
        <li>We do not sell data or use it for advertising.</li>
        <li>Analytics cookies are on only if you accept them.</li>
        <li>You can ask to see, correct or delete your data at <a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>.</li>
      </ul>
    </section>

    <section className="public-prose-card">
      <h2>Controller and contact details</h2>
      <p>The controller is the Mielenosoitukset.fi service, which is run as an independent and non-profit project.</p>
      <p>
        Privacy questions and requests to exercise your rights:{' '}
        <a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>
      </p>
    </section>

    <section className="public-prose-card">
      <h2>What data we process and on what basis</h2>
      <p>The data comes mainly from you, and from the browser and device you use while using the service.</p>
      <ul>
        <li>
          <strong>User account:</strong> username, email address, password hash, display name, profile, permissions and settings.
          Basis: contract, that is, providing the service you requested and the terms of use (Article 6(1)(b) of the GDPR).
        </li>
        <li>
          <strong>Submitting a demonstration:</strong> the name, email address, websites and organization details of the submitter and the organizer. Only the contact details you choose to show are displayed publicly.
          Basis: providing the service you requested.
        </li>
        <li>
          <strong>City admin and organization account applications:</strong> the texts of the application, the cities, the organization details, the applicant's contact details and role, the status of the application and the handling history. Applications are visible to the moderators and, for city admin applications, also to the city admins of the cities applied for.
          Basis: providing the service you requested and a legitimate interest in making sure that only real representatives receive permissions (point f).
        </li>
        <li>
          <strong>Reminders, contacts, suggestions and reports:</strong> email address and the content of the message.
          Basis: handling your request. For a demonstration reminder we also keep the IP address and the browser User-Agent to prevent abuse (legitimate interest).
        </li>
        <li>
          <strong>Campaign sign-ups (fundraising reminder, opening event, volunteers and Pride banner carriers):</strong> email address, name or nickname, optionally the city and free-form additional information, and the answers to the questions on the form. We also store the time of the consent and the version of its text, and whether the address has been confirmed. We do not ask for a phone number or a home address. Volunteers who signed up earlier may also have been asked for a phone number.
          Basis: your consent (point a). We use the data only for the contact you signed up for. You can withdraw your sign-up at any time with the link in the message, and the data is then deleted immediately. The IP address is not stored with the sign-up. To prevent abuse, the number of sign-up attempts is limited using a hashed identifier from which the IP address cannot be derived.
        </li>
        <li>
          <strong>Following demonstrations by email (cities and topic tags):</strong> email address,
          the cities and topic tags followed, the frequency of messages (weekly or immediately), the time of the consent and
          the version of its text, the time of the confirmation, and a list of demonstrations already sent, so that the same one is not
          sent twice. We also store the events of the subscription (subscription, confirmation, summary sent)
          with timestamps and without personal data. The IP address and the User-Agent are not stored. Basis: your consent
          (point a). You can end the subscription at any time with the link in the message, and the data is then deleted immediately.
        </li>
        <li>
          <strong>Security and logs:</strong> IP address, User-Agent, timestamp, the address requested, whether a sign-in or action succeeded, and the reason for an error or abuse. A change history is kept of administrators' actions and of database changes.
          Basis: legitimate interest in protecting the service, the users and the data, and in investigating disruptions and abuse (point f).
        </li>
        <li>
          <strong>Notification emails to the administration:</strong> the notification emails sent to administrators and case handlers contain a tracking image from which we can see when the message was opened. No IP address, browser information or email address is stored from it. Emails sent to users are not tracked.
        </li>
        <li>
          <strong>Page view analytics:</strong> our own aggregate statistics about which pages are viewed. A visitor is not recorded by IP address, cookie or profile, but by a hash that changes weekly and from which a person cannot be identified.
          Basis: legitimate interest in understanding and improving the service.
        </li>
        <li>
          <strong>Matomo analytics:</strong> page views and basic device information using cookies, only if you accept analytics cookies.
          Basis: your consent.
        </li>
      </ul>
      <p>We may also process data to comply with a legal obligation or to establish, exercise or defend a legal claim (points c and f).</p>
    </section>

    <section className="public-prose-card">
      <h2>Public data</h2>
      <p>The details of demonstrations are meant to be published. The name or contact details of the organizer are shown only according to the choices you make in the submission. Public data can also be read by search engines and other services.</p>
    </section>

    <section className="public-prose-card">
      <h2>Cookies</h2>
      <ul>
        <li><strong>Necessary:</strong> cookies for signing in, security and the operation of the service, as well as interface choices and likes stored in the browser. They do not require consent.</li>
        <li><strong>Analytics:</strong> Matomo loads its cookies only after you accept them in the notice at the bottom of the page. Declining is as easy as accepting. Your choice is stored for 180 days in the moso_consent cookie.</li>
      </ul>
      <p>
        <button type="button" className="btn btn-secondary" onClick={() => (window as Window & { mosoConsent?: { open: () => void } }).mosoConsent?.open()}>
          Change cookie choice
        </button>
      </p>
      <p>You can also delete or block cookies in your browser settings. Blocking necessary cookies may break signing in and other functions.</p>
    </section>

    <section className="public-prose-card">
      <h2>Who receives the data</h2>
      <p>The data is processed only by administrators and by the service providers needed to run the service, send emails, make backups and keep the service secure. Service providers process data according to our instructions. Data may be disclosed to an authority on the basis of the law or a binding request. Data is not sold.</p>
      <p>If a service provider processes data outside the European Economic Area, we use the transfer basis and safeguards required by the GDPR.</p>
    </section>

    <section className="public-prose-card">
      <h2>How long data is kept</h2>
      <ul>
        <li><strong>User account and service requests:</strong> as long as the account or request is valid. The data of an open case is kept until the case is closed. The publication and change history of demonstrations may be kept after the event for the history of the service, moderation and legal claims.</li>
        <li><strong>Sign-in logs, abuse reports and error reports (security logs):</strong> kept until further notice to investigate security issues and abuse. After 12 months the IP address is truncated to the network level and replaced with a pseudonym (a keyed hash), and the email address is replaced in the same way. Rows made from the same IP address or email can thus still be linked, for example to investigate repeated harassment, but the original value cannot be read without a separate key that is not kept in the database. The User-Agent is deleted. If an open security case concerns the user, the data is not pseudonymized before the case ends.</li>
        <li><strong>Form submission errors:</strong> form data for 30 days. After 90 days the IP address is truncated and pseudonymized and the User-Agent is deleted.</li>
        <li><strong>IP address and User-Agent of a demonstration reminder:</strong> after 90 days the IP address is truncated and pseudonymized and the User-Agent is deleted. The email address is kept until you cancel the reminder.</li>
        <li><strong>Visit data of the password reset link:</strong> after 30 days the IP address and email address are pseudonymized, and the User-Agent and the hash of the link are deleted.</li>
        <li><strong>Open-tracking data of administration emails:</strong> 90 days.</li>
        <li><strong>History of administrator actions and database changes:</strong> 2 years.</li>
        <li><strong>City admin application:</strong> until it has been handled. The texts of a declined or withdrawn application are deleted 90 days after the decision, and those of an approved application after 365 days. The cities, the status and the dates remain.</li>
        <li><strong>Organization account application:</strong> an unconfirmed application is deleted after a week.</li>
        <li><strong>Appeals and complaints:</strong> the appellant's data is deleted 3 years after the decision. An open appeal is not deleted.</li>
        <li><strong>Fundraising reminder:</strong> at the latest on 17 March 2027. For a reminder that has already been sent, only a hash of the address remains until the same date, so that the message is not sent twice.</li>
        <li><strong>Campaign opening event:</strong> 13 March 2027.</li>
        <li><strong>Campaign volunteers:</strong> after 31 May 2027.</li>
        <li><strong>Pride banner carriers:</strong> by 31 October 2027.</li>
        <li><strong>Following demonstrations:</strong> until you end the subscription, but at most 24 months from the last confirmation. An unconfirmed subscription is deleted after two weeks.</li>
        <li><strong>Unconfirmed sign-ups:</strong> volunteers and Pride banner carriers are deleted after a week, reminders and the opening event after two weeks.</li>
        <li><strong>Backups:</strong> deleted data disappears from the backups as they rotate, at the latest within 90 days.</li>
      </ul>
      <p>Some other logs do not yet have automatic deletion. Their retention periods will be specified. Data may be kept longer if the law requires it or because of a legal claim. Data that is no longer needed is deleted or anonymized.</p>
    </section>

    <section className="public-prose-card">
      <h2>Deleting an account</h2>
      <p><strong>Unused accounts.</strong> If an ordinary account has not been signed in to for 24 months, we send an email about it and delete the account after 30 days unless you sign in. We also remind you 7 days before the deletion. Signing in cancels the deletion. The deletion does not apply to site administrators, organization owners and administrators, accounts with wider permissions, or accounts with an open case.</p>
      <p>When an account is deleted, we delete the sign-in data, the settings and other data stored only for the account, as well as ordinary personal data.</p>
      <p>Data needed to investigate abuse is kept: sign-in and administration logs, abuse reports and moderation cases. In them the name, username, email address and account ID are replaced with an alias (poistettu-…) from which a person cannot be directly identified. IP addresses remain. The data of administrators and other accounts that acted with wider permissions is kept in the same way, so that the actions of the administration can be investigated afterwards.</p>
      <p>The original identifying data is stored encrypted. It can be decrypted only with a key kept outside the service, and only to investigate abuse or because of a legal obligation. The encrypted identifying data and other retained personal data are deleted two years after the account is deleted. After that the remaining records cannot be linked to a person. Basis: legitimate interest (point f).</p>
    </section>

    <section className="public-prose-card">
      <h2>Protecting the data</h2>
      <p>We use encrypted connections, password hashing, restricted permissions, and security and change logs. Perfect security cannot be guaranteed. In the event of a data breach we will notify the authority and, where necessary, you, as the law requires.</p>
    </section>

    <section className="public-prose-card">
      <h2>Your rights</h2>
      <p>You have the right to:</p>
      <ul>
        <li>find out what data about you is processed and get a copy of it;</li>
        <li>ask for incorrect data to be corrected;</li>
        <li>ask for your data to be deleted or its processing to be restricted;</li>
        <li>object to processing based on legitimate interest;</li>
        <li>withdraw your consent at any time. Withdrawal does not affect the lawfulness of earlier processing;</li>
        <li>receive the data you provided yourself in a machine-readable format, where the right to data portability applies.</li>
      </ul>
      <p>The rights are not absolute: for example, a legal obligation or the defence of a legal claim may prevent deletion. We may ask for more information to verify your identity. We reply without undue delay and at the latest within one month.</p>
      <p>Requests: <a href="mailto:tuki@mielenosoitukset.fi">tuki@mielenosoitukset.fi</a>.</p>
    </section>

    <section className="public-prose-card">
      <h2>Complaint to the supervisory authority</h2>
      <p>If you think we process your data unlawfully, you can make a complaint to the Office of the Data Protection Ombudsman. Contact details: <a href="https://tietosuoja.fi/" rel="noopener noreferrer">tietosuoja.fi</a>.</p>
    </section>
  </>;
}
