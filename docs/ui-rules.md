# Public UI rules

Checklist for every public (non-admin) screen. It sits on top of the
[design system](design-system/README.md) (tokens, components, copy basics) and the
[Finnish style guide](finnish-style.md). Where they differ, the design system wins for
look and the style guide wins for language. This file adds the rules for layout,
forms, errors, mobile and accessibility, so a reviewer can tick them off one by one.

The target is **WCAG 2.2 AA** and a site an unhurried 75-year-old can use on a phone
without help. Each rule has an ID (`L1`, `A3`, …). Quote the ID in a review comment or
PR description when a screen breaks it.

## How to use

- **Building a screen:** read this file and the design system first.
- **Reviewing a screen:** go through the checklist at the end. Capture 390px and 1440px,
  light and dark, plus the empty, error, loading and long-text states
  ([visual QA](visual-qa.md)).
- **Changing a rule:** edit this file in the same PR as the code that needs it.
- Persona tests (elderly user, screen reader) are in
  [ui-persona-tests.md](ui-persona-tests.md). Their findings land here as new rules.

## Layout and content (L)

- **L1. One page, one job.** A page has one `h1` and one primary action. A second
  action is visibly secondary.
- **L2. Say where you are.** The `h1` names the page in the user's words
  (*Ilmoita mielenosoituksesta*, not *Lomake*). The browser title says what the page
  is and the site (*Tulevat mielenosoitukset Suomessa | Mielenosoitukset.fi*), not
  only the site name.
- **L3. Content first.** Demonstrations, dates and places come before explanation.
  No hero or banner pushes the main content below the first screen on mobile.
- **L4. Left-aligned content pages.** Centred headings only in heroes and on cards
  (design system, *Consistency*).
- **L5. One column on mobile.** No horizontal scroll at 320px wide. No content hidden
  behind hover. No two-column forms under 640px.
- **L6. Reading width.** Body text lines stay under about 75 characters.
- **L7. Do not repeat prompts.** One login prompt per page, not one per card.
- **L8. No dead ends.** Every empty, error, success and expired state offers the next
  step as a link or button (*Palaa kalenteriin*, *Yritä uudelleen*).
- **L9. Show what is certain.** Dates, times, places and cancelled status are never
  hidden behind a tap. Cancelled shows the word *Peruttu*.
- **L11. Start with what it is.** A page opens with its title, then the primary fact.
  Long secondary lists (other dates of a recurring event, past dates, related items)
  come after, collapsed or under a labelled heading. Past items are hidden or labelled
  *Menneet*.
- **L12. Start simple.** On a form, offer the plain choice first and the shortcut
  (Facebook import, autofill) second. Say how long it takes (*noin 5 minuuttia*).
- **L10. Icons support, never replace.** Every icon sits beside text or has an
  accessible name. No emoji, no decorative icon rows on headings.

## Copy and tone (C)

- **C1. Finnish, plain, factual.** Short sentences, one idea each, no hype, no
  exclamation marks in factual text, no side taken on any cause. See
  [finnish-style.md](finnish-style.md).
- **C2. Buttons name the result.** *Lähetä ilmoitus*, *Tallenna asetukset*, not *OK*,
  *Lähetä* or *Jatka* alone.
- **C3. Links make sense out of context.** No *tästä* or *lisää*. A screen reader user
  who lists links must still know where each goes. Use *Lue lisää keräyksestä*.
- **C4. No jargon.** No *token*, *MFA*, *API*, *käyttöliittymä* in user-facing text
  unless the page is for developers. Say *vahvistuskoodi*, *kaksivaiheinen
  tunnistautuminen* once with a short explanation.
- **C5. Say what happens next.** Before a risky or irreversible action the screen says
  what will change and what cannot be undone. After it, the screen confirms what
  happened in one sentence.
- **C6. Dates and numbers are Finnish.** `9.11.2026`, `17.00–19.00`, counts agree with
  the noun (design system, *Content fundamentals*).
- **C8. No technical terms in labels.** Not *tagit*, *.ics*, *RSS*, *JPEG, PNG, WebP*,
  *megapikseliä*, *pp.kk.vvvv*, *Suodattimet*. Say *Aiheet*, *Lisää kalenteriin*,
  *Rajaa*, *Kuva (enintään 5 Mt)*. Give a date example instead of a format code.
- **C9. Repeated links carry their object.** Six *Kutsu kavereita* links read the same
  in a link list. Add the event name to the accessible name (`aria-label="Kutsu
  kavereita: <nimi>"`, which keeps the visible text at its start). Same for
  *Lue lisää*, *Organisaation profiili*.
- **C10. Dates in prose have a year.** *15.2.2027 asti*, not *15.2. asti*.
- **C11. No internal system text** (*Seuraaminen on tilapäisesti poissa käytöstä…*).
  Hide it, or say in one sentence what the user can do.
- **C7. Strings live in the catalog.** No Finnish text hard-coded in components. Leave
  `en` and `sv` to human translators.

## Forms and input (F)

- **F1. A visible label on every field**, above the field, never only a placeholder.
  Placeholders are examples (*esim. 12.12.2026*), not instructions.
- **F2. Mark the odd one out.** Say *(vapaaehtoinen)* on optional fields when most are
  required, otherwise mark required ones with the word *pakollinen*, not only `*`.
- **F3. Right input type and `autocomplete`.** `type="email"`, `type="tel"`,
  `autocomplete="email"`, `new-password`, `current-password`, `one-time-code`. Phone
  keyboards open the right layout via `inputmode`.
- **F4. Help text before the field**, tied to it with `aria-describedby`. Password
  rules are visible before the user types, not after the first failure.
- **F5. Never block paste** in any field, including passwords and codes.
- **F6. Long forms go in steps or sections** with headings. Show progress
  (*Vaihe 2/3*). Never lose entered data on error or back navigation.
- **F7. One submit button**, 44px or larger, disabled only while sending, with a busy
  label (*Lähetetään…*). Prevent double submit.
- **F8. Choices.** Few options (up to 5): radio buttons. Many: a select or search.
  Checkboxes for yes/no consent, never pre-ticked for marketing or notifications.
- **F9. Dates.** Prefer a plain typed field with a format hint over a custom calendar
  widget. A native date picker is acceptable if the typed form also works.
- **F10. Captcha and anti-spam never block users who cannot see or hear.** Offer an
  accessible alternative or none (honeypot, rate limits).
- **F12. One required marker style on the whole site.** Same word or symbol with a
  legend on every form (contact and submit must not differ).
- **F13. Dialogs with a field focus that field first**, not the close button.
- **F11. Timeouts warn first.** A session or form that expires says so ahead of time
  and keeps the input.

## Errors, loading and feedback (E)

- **E1. Say what, where and how to fix.** *Sähköpostiosoite puuttuu @-merkin.
  Tarkista osoite.* Not *Virheellinen syöte*. Never show raw API text, status codes
  or stack traces.
- **E2. Errors sit next to the field** (text under it, `aria-describedby`,
  `aria-invalid="true"`) and also in a summary at the top for forms with more than
  three fields. Focus moves to the summary or the first invalid field after submit.
- **E3. Never colour alone.** Errors carry text and an icon. Success likewise.
- **E4. Announce changes.** Results, errors and loading that appear without a page load
  go in a live region: `role="status"` for information, `role="alert"` for errors
  only. The region exists in the DOM before it is filled.
- **E5. Loading is visible and bounded.** A skeleton or *Ladataan…* line within 200ms.
  After about 10 seconds say it is slow and offer *Yritä uudelleen*.
- **E6. Network and server failure are blameless.** *Yhteys katkesi. Tietojasi ei
  menetetty. Yritä uudelleen.* Say whether the data was saved.
- **E7. Confirm destructive actions** with a dialog that names the object and has a
  clearly labelled safe option. Danger buttons are red and never the default focus.
- **E8. Toasts are never the only record.** Anything important stays on the page or
  arrives by email. Toasts stay at least 6 seconds, are dismissable and pause on hover
  and focus.
- **E9. 404 and 500 pages** keep the site header, say plainly what happened and link
  to the front page and the calendar.

## Mobile and touch (M)

- **M1. Tap targets at least 44×44px** with 8px between neighbours (`touch-target`).
- **M2. Thumb reach.** Primary actions are in the lower half or sticky. No hover-only
  menus.
- **M3. Text at least 16px** in inputs (prevents iOS zoom) and body. Never disable
  pinch zoom (`user-scalable=no` is forbidden).
- **M4. Orientation and 200% zoom.** Both portrait and landscape work. At 200% browser
  zoom and 320px viewport nothing is clipped or needs sideways scroll (WCAG 1.4.10).
- **M8. Body and form text at least 16px;** meta text such as counts and captions at
  least 14px; never 12px uppercase labels as the only way to find something.
- **M9. No overlap at 320px or 200% text.** Never `white-space: nowrap` on text that
  can wrap (fixed bars, banners, buttons, badges).
- **M10. Fixed bars stay small.** A banner or sticky bar takes at most a fifth of the
  viewport at 320px and 150% text, and has a close button that is a real target.
- **M5. Fast on slow phones.** No layout shift when images or fonts load (reserve
  space). Images have width and height and use lazy loading below the fold.
- **M6. Safe areas.** Fixed bars respect `env(safe-area-inset-*)`.
- **M11. Checkboxes and radios are at least 24px,** with the label also clickable.
- **M7. Links and buttons not too close** in lists: a miss tap must not trigger
  *Peru* instead of *Muokkaa*. Destructive actions are separated.

## Accessibility (A)

Everything here is required, not optional polish. Automated checks (axe) catch about a
third of the problems. The rest needs a keyboard and a screen reader
([ui-persona-tests.md](ui-persona-tests.md)).

### Structure

- **A1. Landmarks.** `header`, `nav` (with a label if more than one), one `main`,
  `footer`. All content lives in a landmark.
- **A2. Skip link** *Siirry sisältöön* first in tab order, visible on focus, target is
  `main` with `tabindex="-1"`.
- **A22. Skip link is the first element in the DOM and the first tab stop,** before
  any banner (fundraising bar, cookie bar, notices).
- **A23. Cards are one stop, not three.** A listing card exposes one link (the title)
  to keyboard and screen reader; the image link is `aria-hidden` with
  `tabindex="-1"` and secondary actions are separate, clearly named controls.
  Facts on a card are labelled (*Päivä*, *Aika*, *Paikka*), visually hidden when the
  layout already makes them clear.
- **A24. Alerts only when needed.** A permanent `role="alert"` for something visible
  only in one viewport is announced everywhere. Hide such regions with `hidden`, not
  just CSS offscreen, and use `role="status"` unless it is an error.
- **A25. A role that hides children is never put on a container.** `role="link"`,
  `button`, `img` or `heading` on an element that holds date, place or status hides
  them in browse mode. Use a real link on the title and keep the rest as plain text.
- **A26. Same role, distinct name.** Two `region` or `nav` landmarks never share an
  accessible name (listing tools *Rajaa*, results *Hakutulokset*).
- **A27. `dl` holds only `dt` and `dd`** (optionally wrapped in `div`). Buttons and
  status text go inside a `dd`.
- **A28. ARIA id references exist in every state.** Set `aria-controls`,
  `aria-describedby` and `aria-labelledby` only when the target is rendered, also in
  loading, error and empty states.
- **A29. Tag links read cleanly.** The `#` is decoration (`aria-hidden`), so a screen
  reader says *ilmasto*, not *hash ilmasto*. Tag groups have a label.
- **A30. Every state the app can render has `main`, a heading and a next step,**
  including the API-down page and 404 (L8). No page without landmarks.
- **A3. Headings.** One `h1`, no skipped levels, never chosen for size. A heading is
  never empty. Cards in a list use a heading or a list item with a link, not both
  duplicated.
- **A4. Language.** `<html lang="fi">`; Swedish and English passages inside a Finnish
  page carry their own `lang`.
- **A5. Title per route.** Updates on client navigation. After a client-side route
  change, focus moves to the new `h1` (or `main`) and the change is announced.
- **A6. Lists are lists.** Event lists use `ul`/`li`; tables only for tabular data
  with `th scope`. The calendar grid is a real table or grid with labelled cells
  (*maanantai 9.11., 3 mielenosoitusta*), not a pile of `div`.

### Keyboard and focus

- **A7. Everything works with keyboard only,** in a logical order matching the visual
  order. No keyboard trap. No positive `tabindex`.
- **A8. Visible focus** on every interactive element: 3px `product-primary` outline,
  3px offset, 3:1 against its neighbours, in both themes.
- **A9. Dialogs.** Move focus in on open, trap it inside, close on Esc, return focus
  to the trigger. Use `role="dialog"`, `aria-modal`, a label. Background is inert.
- **A10. Menus and filters** operate with Enter/Space and arrows only where the
  pattern requires it. Prefer simple disclosure buttons (`aria-expanded`) over
  complex menu roles.
- **A11. Controls are the right element.** Buttons are `button`, navigation is `a`
  with `href`. No `div onClick`. A link never opens a dialog and a button never
  navigates.

### Names and state

- **A31. Rich-text editors expose role and name** (`role="textbox"`, `aria-multiline`,
  Finnish label), and their toolbar buttons have Finnish names.
- **A12. Every control has an accessible name** that contains its visible label text
  (WCAG 2.5.3). Icon-only buttons have `aria-label` in Finnish.
- **A13. State is exposed.** `aria-expanded`, `aria-pressed` on filter chips,
  `aria-current="page"` on the active nav link and calendar day, `aria-busy` while
  loading, `aria-disabled` with an explanation when a disabled button needs one.
- **A14. Images.** Content images have meaningful `alt` (the demonstration poster
  says what it shows, or `alt=""` when the same text is next to it). Decorative icons
  and images are `aria-hidden` or `alt=""`. Map images say what they show and give
  the address as text.
- **A15. Text alternatives for status.** Badges (*Peruttu*, *Tänään*) are text. A
  pride gradient or colour dot is never the only signal.
- **A16. Links to files and new tabs say so.** *(PDF, 2 Mt)*, *(avautuu uuteen
  välilehteen)*. Avoid `target="_blank"`; if used, add `rel="noopener"`.
- **A17. Don't read decoration.** Pseudo-element content, separators and repeated
  icons are hidden from assistive technology.

### Colour, motion and time

- **A18. Contrast.** Text 4.5:1 (large 3:1), UI components and focus rings 3:1, in
  light and dark. Use tokens; known gaps are listed in the design system and are
  fixed when touched.
- **A19. Respect user settings.** `prefers-reduced-motion` turns off hover lift,
  slide-ins and smooth scroll. `prefers-color-scheme` and the site toggle both work.
  Layout survives user text spacing overrides (WCAG 1.4.12) and 200% text size.
- **A20. No time pressure.** No auto-advancing carousels, no content that vanishes on
  its own except toasts (E8).
- **A21. Reflow of dynamic content.** New content inserted above the user's position
  never moves what they are reading or focusing.

## Trust and safety copy (T)

- **T1. Say who and why** before asking for personal data. One line: what we collect,
  why, link to *Tietosuoja*.
- **T2. No dark patterns.** Reject and accept have equal weight (cookie bar). No
  guilt text, no hidden opt-outs, no countdown pressure.
- **T3. Emails and codes.** Tell the user which address a code went to, how long it
  works, where to look (*Katso myös roskaposti*) and how to resend it.
- **T5. Organiser contact is visible on purpose, not scrapeable.** Organisers publish
  their contact deliberately, so keep it visible as a clear *Lähetä sähköpostia* link
  or button with the address shown. Do not put the raw address in server-rendered
  HTML: assemble it in the browser (or fetch it from a small endpoint) and give
  no-JS users a fallback text that points to the contact form. The accessible name says
  who it writes to (*Lähetä sähköpostia: <järjestäjä>*). Personal data of anyone who
  did not publish it themselves is never shown.
- **T4. Reporting.** Every demonstration page has an easy, visible *Ilmoita
  virheestä* path.

## Review checklist

Copy into the PR description for any UI-affecting change and tick what applies.

```
- [ ] 390 and 1440, light and dark, empty/error/loading/long-text states captured
- [ ] One h1, no heading skips, landmarks present (A1, A3)
- [ ] Keyboard only: reaches everything, visible focus, no trap (A7, A8)
- [ ] Dialogs trap focus, Esc closes, focus returns (A9)
- [ ] Every control named, icon-only buttons have Finnish aria-label (A12)
- [ ] Forms: labels, autocomplete, errors linked and announced (F1, F3, E2, E4)
- [ ] Contrast 4.5:1 text / 3:1 UI in both themes (A18)
- [ ] 200% zoom and 320px: no clipping or sideways scroll (M4)
- [ ] prefers-reduced-motion honoured (A19)
- [ ] Copy: Finnish, plain, buttons name the result, links make sense alone (C1–C3)
- [ ] Next step offered on every end state (L8)
- [ ] Skip link first tab stop; cards one stop each (A22, A23)
- [ ] 320px / 150% text: no overlap, fixed bars small (M9, M10)
- [ ] No tech terms in labels; repeated links carry the object (C8, C9)
- [ ] No role link/button/img on containers; landmark names unique; ARIA ids exist (A25-A28)
- [ ] axe scan: no serious/critical violations
```

## Automated checks

- Run the dangling-id scan (`aria-*` references point to existing ids) next to axe;
  it caught a broken `aria-controls` on the cities page.
- Run axe-core (`4.10.x`) on each captured route and fix `serious` and `critical`
  violations before SHIP. `moderate` ones go in the review notes.
- Playwright screenshots at 390 and 1440, both themes: see
  [visual-qa.md](visual-qa.md).
- Unit-test contracts that are cheap: every `img` has `alt`, every `input` has a
  label, every dialog has a name. Add them next to the component test.

## Known gaps (update when fixed)

- Source contrast gaps listed in the design system (*States and accessibility*).
- Full persona test findings: see [ui-persona-tests.md](ui-persona-tests.md) once
  filled in.
