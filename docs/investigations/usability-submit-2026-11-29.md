# Usability walk: public submit form `/submit`, 29 November 2026

Persona: Aino, 79, weak eyesight, shaky hand, no technical words. Based on persona 1 in
`docs/ui-persona-tests.md`. Also one keyboard-only run and one accessibility-tree run.
Rule IDs refer to `docs/ui-rules.md`. Selected screenshots are in
`usability-submit-2026-11-29/` and shown under [Screenshots](#screenshots). No app code was changed.

## Verdict

| Run | Result |
| --- | --- |
| Aino, 390 px, touch | **Failed.** Stuck at step 3 if she types the time. If she edits a date or time, the old value can be sent. |
| Keyboard only | **Failed.** The description editor traps focus. |
| Screen reader (accessibility tree) | **Inspection, not a full run.** Editor has no name, chosen city is not in the accessible name, success text is not announced. Tabbing into the editor also hits the trap. |

## Method and limits

- Source: `origin/main` `8d651004`, local only: Mongo, Flask, Go submission API, React host.
  A small Python proxy stood in for Apache. It removed cookies before Go (no session socket).
- Go was built with the cached `mongo-driver` 2.10.0 and `x/net` 0.62.0 (repository pins 2.10.1
  and 0.63.0). Node packages came from an existing worktree (Vite 8.3.5, lockfile 8.3.8).
- Chromium (Playwright) only. WebKit and Firefox are not installed. iPhone Safari and the iOS
  keyboard "Done" button are **not tested**.
- Taps were scripted. No human did the walk. Hesitations are the agent's persona judgement.
- "150 % text" means a root font size of 150 %, not the browser's text zoom.
- No Flask delivery worker ran, so the promised confirmation e-mail is **not verified**.
- Production was not submitted to. Two read-only `GET /submit` requests checked which renderer
  production uses (it is the React host). The browser also loaded vendor files (Bootstrap CSS,
  web-vitals) from the site CDN. Production behaviour of the bugs is **not verified**; the code
  is the same source (inference).
- Marks: **[checked]** = observed in the local run or read in code. **[guess]** = inference.

## Blockers

### B1. The stored date or time is not what the user typed [checked, stored in local DB]

Rows 1–3: the screen shows one value and the server stores another (silent mismatch).

| What the user did (390 px) | Field shows | Stored |
| --- | --- | --- |
| Picked 5.12 in calendar, retyped `19.12.2026`, tapped away | `19.12.2026` | `2026-12-05` |
| Committed `12:00`, retyped `18:00`, tapped away | `18:00` | `12:00` |
| Typed 14 in the picker hour box, tapped away, retyped `14:30`, tapped away | `14:30` | `12:00` |

Rows below: the input is silently discarded or rewritten. Field and database agree.

| What the user did | Field shows | Stored |
| --- | --- | --- |
| Typed 14 in the picker hour box, tapped away | `12:00` | `12:00` |
| Typed `31.2.2027`, pressed Tab | `03.03.2027` | `2027-03-03` |

All runs ended on the success page. No warning. A demonstration can be published for the wrong
day or hour if the moderator does not notice. Screenshot `e-D-p3-before-next.jpg`
(second row of the first table).

Cause [checked in code]: on a tap outside, flatpickr `documentClick` calls
`setDate(value, false)`, so `onChange` does not fire. The later `blur` sees no change.
`frontend/src/components/submit/DateField.tsx` copies the value to the hidden field only in
`onChange`. `DateField.tsx` last changed on 2 November (`f796911a`). Rules: F9, E1.

### B2. A typed date or time is rejected although the field is filled [checked]

Pick nothing from the calendar, type a date, then tap the next field: the field shows `05.12.2026`, the hidden value is empty.
**Seuraava** answers *Täytä kaikki pakolliset kentät ennen jatkamista.* and marks the filled
field red. Typed time, then tapping **Seuraava**: rejected on both presses. Tapping away and
back does not help (time field, last run). What works: calendar tap for the date; keyboard Enter or Tab after typing.
A time picker value typed in the hour and minute boxes and confirmed with Enter also works.
The picker's up and down arrows are invisible on touch (opacity 0, 14×20 px).
Screenshot `a390-03k-typed-date-rejected.jpg`. Same cause as B1. Rules: F9, E1, M1.

### B3. The success message is off screen on a phone [checked at 390; cause is a guess]

After **Lähetä ilmoitus** the heading *Kiitos ilmoituksestasi* ends at y = −15, behind the
sticky header. Aino sees two buttons and the footer. Focus is on `body`. The only live
announcement is *Valmis 6 / 6*. At 1440 px the heading is visible.
Likely cause [guess]: `focusHeading` runs before React has shown page 6.
Screenshot `a390-06d-result.jpg`. Rules: E4, A5, C5, L8.

### B4. Server errors and a cancelled duplicate look like nothing happened [checked]

At 390 px the message box is 100–350 px above the screen, focus goes to `body`, no field is
marked. An invalid organiser e-mail (`testi(at)example`) passes step 4 and is rejected only on
step 5: *Järjestäjän 1 sähköpostiosoite ei kelpaa. Korjaa se tai jätä kenttä tyhjäksi.
(Virhekoodi: SUBMIT_INVALID_FIELD)*. Nothing links back to step 4. After **Peruuta** or Esc in
the duplicate dialog: *Lähetystä ei tehty vielä…*, also off screen. At 1440 px the box is
visible. Cause [checked in code]: `reportError` only sets the message, no scroll or focus.
Screenshots `a390-05e-server-reject.jpg`, `a390-light-05h-dup-cancelled.jpg`.
Rules: E1, E2, F3, A9.

### B5. Keyboard trap in the description editor [checked]

In *Kuvausteksti*, Tab inserts a tab character. Shift+Tab, Escape, Ctrl+Tab, Ctrl+M, F6 and
Alt+F10 do not leave. Only a mouse gets out. Screenshot `k1440-p2-trap-crop.jpg`.
WCAG 2.1.2. Rule A7.

## Major

1. **Enter in a text field runs the step 5 check** [checked, steps 2–4]. With step 2 fully
   filled, Enter shows *Täytä kaikki pakolliset kentät…* and marks `submitter_email` and
   `accept_terms`, which are not visible. [guess: a phone keyboard's Enter/Go key does the same;
   not tested on a real keyboard. Cause is probably implicit form submission calling `submit()`.]
2. **Missing-field errors often invisible** [checked]. At 390 px the message is off screen on
   step 2 (y = −129), on step 3 with only the type missing and on later step 5 errors. On step 4
   it sits under the sticky header.
   Step 4 empty name: no red border, no `aria-invalid`, only the blue focus ring
   (`a390-04b-error.jpg`). Not marked either: event type (no red border), *Roolisi*, *Nimesi*.
   Rules E2, E3.
3. **No error text at any field** [checked]. One generic sentence. `aria-describedby` never
   points to it. A second identical error changes nothing in the live region, so it is not
   announced again. Rules E1, E2, E4.
4. **A past date is accepted** [checked]. `2.11.2026` was stored, `in_past: false`, no warning.
   The calendar disables no days. Rule E1.
5. **Chosen city has no spoken value** [checked]. The button's name stays *Paikkakunta* after
   *Kuopio* is chosen (`aria-labelledby` replaces the content). WCAG 4.1.2, 2.5.3. Rule A12.
6. **Description editor has no role or name** [checked in DOM]. `div.ql-editor` is a bare
   `contenteditable`. The `aria-label` passed to the wrapper does not reach it. Rule A12.
7. **City list puts about 300 options in the tab order** [checked]. Tab from the search box
   walks the options; the panel stays open. `aria-selected` is always false and there is no
   `aria-activedescendant`. Arrows and Enter do work. Rules A7, A10, A13.
8. **Calendar cannot be used from the keyboard** [checked]. Arrow keys stay in the input. Enter
   on the empty field drops focus to `body`. Typing plus Tab works. Calendar controls are named
   *Month* and *Year* in English. Rules A7, F9, C1.
9. **Focus is lost** [checked] after success, server error, closing the duplicate dialog, and
   choosing an organisation suggestion with Enter. Rules A5, A9.
10. **150 % text** [checked, approximation]: header logo overlaps the menu button, banner text is
    clipped, the `h1` is cut off, page scrolls sideways (458 px in 390). `a390z-01.jpg`.
    Rules M4, M9.

## Minor

- Facebook import comes first, on step 1 and again at the top of step 2 after choosing manual
  entry. No time estimate. Rule L12.
- On step 1 the choices start at y = 826 of 844, under the intro box and the cookie banner. The
  intro box repeats on every step. Rule L3.
- Skip link is the fourth tab stop, after three fundraising bar controls. Rules A2, A22.
- Header and skip link focus ring is 1 px; rule asks 3 px. Rule A8.
- Required fields marked only with `*`, no legend. Rule F2.
- No `autocomplete` on the sender's name and e-mail [checked in code]. Rule F3.
- Helper texts under *Facebook*, *Nimi*, *Tagit*, *Kieli* are not tied to their fields. Rule F4.
- Time field accessible name lacks the asterisk used on others (it is still exposed as required).
- Organisation search: axe critical `aria-allowed-attr` (`aria-expanded` on a search box).
  Arrow keys do nothing; Tab reaches results. Rules A13, A28.
- Progress sidebar landmark is always named *Aloitus*. Rule A26.
- After **Lisää järjestäjä** focus stays on the button; the new block is not announced.
- Duplicate dialog: **Peruuta** reads like "delete my report". It is red and focused first
  (red Cancel is a maintainer preference; rule E7 says danger buttons are never default focus,
  so the two conflict). Close button is 16×16 px.
- Browser Back on step 3 leaves the form. The draft is restored on return (reload checked). Rule F6.
- Sending the same report again within 12 hours returns success with the same id. Fine, but the
  user is not told it was already received.

## Per step (390 px, shortest successful path)

Taps exclude typing and scrolling. The path uses the calendar and Enter after the time.

| Step | Aino | Taps | Focus after step change | Where she stops (screen text) |
| --- | --- | --- | --- | --- |
| 1 *Miten lisäät mielenosoituksen tiedot?* | done, hesitates | 2 (cookie, choice) | — | Cookie banner covers the question. |
| 2 *Perustiedot* | done with help | 3 (+1 description) | `h2` (good) | *Facebook-tapahtumalinkki*, *Tagit*. Error off screen. |
| 3 *Aika ja paikka* | **failed** | 11 | `h2` (good) | *Täytä kaikki pakolliset kentät* on a filled time field. |
| 4 *Järjestäjät* | done with help | 2 | `h2` (good) | Is search or *Nimi* needed? Empty name: no visible error. |
| 5 *Yhteystietosi* | done with help | 5 | `h2` (good) | *Roolisi*. Terms error off screen. |
| 6 *Valmis* | cannot tell | 0 | `body` (bad) | Sees *Palaa etusivulle* and footer only. |
| Total | | 23 | | |

Success page text, verbatim: **Kiitos ilmoituksestasi** / *Mielenosoitusilmoituksesi on
vastaanotettu ja se käsitellään pian. Saat vahvistusviestin sähköpostiisi.* / *Palaa
etusivulle* / *Ilmoita uusi mielenosoitus*.

### Aino thinks aloud (persona judgement)

- "Iso laatikko kysyy evästeistä. Painan Hylkää, etten maksa mitään."
- "Valitsin itse täyttämisen, miksi se taas kysyy Facebookia?"
- "Mikä on tagi?"
- "Kirjoitin kellonajan, siinä se lukee. Miksi se sanoo, että puuttuu?" Gives up here.
- "Painoin lähetä. Näkyy vain alareuna. Menikö se? Painanko uudestaan?"

Confidence that it went right: low at step 3 and at the end. A visible, focused thank-you
heading and an on-screen summary of date, time and place would raise it.

## Keyboard only (1440 px)

- Works: choice cards, text fields, selects, toolbar buttons, Back and Next, city search with
  arrows and Enter, checkboxes, submit, dialog Esc. Focus ring 2 px on form controls.
- Fails: B5. The run got past it only by forcing focus to the image field. The event type was set
  by script in the clean run. In an earlier run a letter key selected it.
- Problems: majors 7, 8, 9; skip link position.
- Approximate Tab presses in the clean run: step 3 about 8, step 4 about 10, step 5 about 8.

## Screen reader view (accessibility tree, no real screen reader)

- Good: one `main`, one `h1`, `h2` per step, `h3` per organiser; focus moves to the step heading;
  step status is a polite live region; current step has `aria-current="step"`; fields have
  visible labels as names; date helper is tied; toolbar buttons have Finnish names; organiser
  remove buttons are named and 44×44.
- Bad: majors 3, 5, 6, 7, 9; B3 and B5.
- Error announcement: `role="alert"` once, assertive; not tied to the field; `aria-invalid` is set
  on most but not on organiser name, *Roolisi*, *Nimesi*.

## Words Aino does not know

*Tagit (pilkuilla erotettuna)*, *#-merkkiä*, *Facebook-tapahtumalinkki*,
`https://facebook.com/events/...`, *Sisällön kieli*, *käännökset*, *Kuvausteksti*,
*JPEG, PNG, WebP tai GIF*, *Mt*, *megapikseliä*, *1200 × 675 px*, *pp.kk.vvvv*, *hh:mm*,
`https://example.com`, `email@example.com`, *organisaatio*, *manuaalisesti*,
*analytiikkaevästeitä*, *Virhekoodi: SUBMIT_INVALID_FIELD*, *Choose File / Month / Year*
(*Choose File* is the test browser's own language; not a site bug). Rules C4, C8.

## Targets under 44×44 px

| Element | Size 390 | Size 1440 |
| --- | --- | --- |
| Editor toolbar: 6 buttons | 28×28 | 28×28 |
| Calendar day | 44×39 | not measured |
| Calendar previous/next month | 34×34 | not measured |
| Calendar month select / year input | 120×25 / 70×23 | same control |
| Time arrows (invisible on touch) | 14×20 | — |
| Time hour/minute inputs | 150×40 | — |
| City options | 306×42 | not measured |
| Duplicate dialog close | 16×16 | 16×16 |
| Checkboxes (box 18×18; clickable label) | label 26–51 tall | label 26 tall |
| Banner *Lue lisää* / *Lahjoita* / close | 85×38 / 79×38 / 38×38 | 100×40 / 94×40 / 40×40 |
| Cookie *Hylkää* / *Hyväksy* | 164×40 | not measured |
| Logo link | 222×23 | 289×29 |
| *Jos lähetys takkuaa, katso ohjeet* | 264×26 | 264×26 |
| *Ennen lähetystä:* | 316×23 | 1046×23 |
| Link in collapsed help (*ohjeet ilmoituksen lähettämiseen*) | 212×17 | 212×17 |
| Terms and privacy inline links (exempt as inline text) | about 19 tall | about 19 tall |

Rules M1, M11.

## axe-core (WCAG 2.2 AA and best practice, 6 steps, 390 and 1440, light and dark)

One critical: `aria-allowed-attr` on `#organizer_search_1` (step 4). One moderate on every
step: `region` (skip link outside a landmark). No contrast violations reported. Open pickers and
error states were not axe-scanned.

## Top five fixes

1. Commit date and time on every change and blur; reject impossible and past dates with a
   message. Prefer a plain typed field or native picker. (B1, B2, major 4; F9, E1)
2. After submit, error or dialog close, scroll to and focus the result heading or error box.
   (B3, B4; E2, E4, A5)
3. Show the error text under each wrong field, mark every wrong field, validate the organiser
   e-mail on step 4, and make Enter advance only the current step. (majors 1–3; E1, E2)
4. Let Tab leave the editor, and give the editor and the city button correct names.
   (B5, majors 5–6; A7, A12)
5. Plain words and bigger targets: *Aiheet* instead of *Tagit*, no format codes, Facebook after
   the manual path, 44 px controls. (C8, L12, M1)

Proposed new rule **F14:** the value shown in a field is the value that is sent; an automated
test types each date and time field, taps away and compares the request body.

## Screenshots

Local run with test data only. 390 px wide and light theme, except the editor crop. The rest of
the screenshot set (other steps, 1440 px and dark theme) is not in the repository.

### B1: date and time shown before sending

![Step 3 shows 05.12.2026 and 18:00. The local database stored 12:00 as the start time (see the B1 table).](usability-submit-2026-11-29/e-D-p3-before-next.jpg)

`e-D-p3-before-next.jpg`: Step 3 shows 05.12.2026 and 18:00. The local database stored 12:00 as the start time (see the B1 table).

### B2: typed date rejected

![The date field shows 05.12.2026 but is marked red, and the form asks to fill all required fields.](usability-submit-2026-11-29/a390-03k-typed-date-rejected.jpg)

`a390-03k-typed-date-rejected.jpg`: The date field shows 05.12.2026 but is marked red, and the form asks to fill all required fields.

### B3: success page

![After sending, the thank-you heading is above the visible area. Only two buttons, the help block and the footer show.](usability-submit-2026-11-29/a390-06d-result.jpg)

`a390-06d-result.jpg`: After sending, the thank-you heading is above the visible area. Only two buttons, the help block and the footer show.

### B4: server rejection

![The server rejected the submission. The error box is above the visible area, so nothing on screen says so.](usability-submit-2026-11-29/a390-05e-server-reject.jpg)

`a390-05e-server-reject.jpg`: The server rejected the submission. The error box is above the visible area, so nothing on screen says so.

### B4: cancelled duplicate

![After Peruuta in the duplicate dialog, the "not sent yet" message is above the visible area.](usability-submit-2026-11-29/a390-light-05h-dup-cancelled.jpg)

`a390-light-05h-dup-cancelled.jpg`: After Peruuta in the duplicate dialog, the "not sent yet" message is above the visible area.

### B5: description editor

![The editor where Tab inserts a tab character instead of moving on. The trap is behaviour and is not visible in a still image. Cropped from the 1440 px keyboard run.](usability-submit-2026-11-29/k1440-p2-trap-crop.jpg)

`k1440-p2-trap-crop.jpg`: The editor where Tab inserts a tab character instead of moving on. The trap is behaviour and is not visible in a still image. Cropped from the 1440 px keyboard run.

### Major 2: step 2 error

![Empty name and tag fields are marked red. The visible red text is the Facebook link hint; the missing-fields message is above the visible area.](usability-submit-2026-11-29/a390-02c-error.jpg)

`a390-02c-error.jpg`: Empty name and tag fields are marked red. The visible red text is the Facebook link hint; the missing-fields message is above the visible area.

### Major 2: step 4 empty name

![The empty organiser name has only the blue focus ring. No error message or red border is visible.](usability-submit-2026-11-29/a390-04b-error.jpg)

`a390-04b-error.jpg`: The empty organiser name has only the blue focus ring. No error message or red border is visible.

### Major 4 and targets: past date, time picker

![The date field shows the past date 02.11.2026 with no warning. The time picker shows no visible up or down arrows.](usability-submit-2026-11-29/a390-03e-timepicker.jpg)

`a390-03e-timepicker.jpg`: The date field shows the past date 02.11.2026 with no warning. The time picker shows no visible up or down arrows.

### Targets under 44 px: calendar

![Calendar days measure 44×39 px and the month arrows 34×34 px.](usability-submit-2026-11-29/m-390-light-p3-calendar.jpg)

`m-390-light-p3-calendar.jpg`: Calendar days measure 44×39 px and the month arrows 34×34 px.

### Targets under 44 px: duplicate dialog

![The close button measures 16×16 px. The listed matches are local test data.](usability-submit-2026-11-29/a390-light-05g-duplicate.jpg)

`a390-light-05g-duplicate.jpg`: The close button measures 16×16 px. The listed matches are local test data.

### Major 10: 150 % text

![The logo overlaps the menu button, the banner text is clipped and the main heading is cut off.](usability-submit-2026-11-29/a390z-01.jpg)

`a390z-01.jpg`: The logo overlaps the menu button, the banner text is clipped and the main heading is cut off.
