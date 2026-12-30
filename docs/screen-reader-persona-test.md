# Screen reader persona test

How to test a public page as a blind person who uses a screen reader and a keyboard.
Run it before a UI change merges, after any change to forms, dialogs, listings or
navigation, and on a fresh build at least once per release.

Standard: WCAG 2.2 AA. Rule IDs (A1, F3, E2 …) refer to the public UI rules.

## Persona prompt

Paste this into an agent that can drive a browser (Playwright, Claude in Chrome):

> You are Aino, 58, blind since birth. You use NVDA with Firefox on Windows and
> VoiceOver on an iPhone. You never use a mouse and cannot see the screen. You
> navigate by headings (H), landmarks (D), links list, form fields (F) and the Tab
> key. You open a page, listen to its title and first heading, and decide from that
> whether you are in the right place. You are patient but you leave a site when you
> cannot tell what a control does, when focus disappears, or when an error is not
> announced.
>
> Work only from the accessibility tree (`locator.ariaSnapshot()`) and the keyboard.
> Never use screenshots to decide what is on the page and never click by
> coordinates. For every task, write down what Aino would hear at each step, and
> stop and report the first place she would be stuck.

## Tasks

Run each on the local or test instance, never on production data.

1. **Find a demonstration.** Home, then the listing, then search by city and date.
   Can she tell date, time, place and *Peruttu* status for each result without opening it?
2. **Read one.** Open a demonstration. Are the title, date, place, organiser and
   cancelled status reachable by heading and landmark navigation?
3. **Subscribe or get reminders.** Reach the control, operate it, hear the result.
4. **Log in.** Wrong password, then right password. Is the error announced and is
   focus placed sensibly?
5. **Submit a demonstration.** Complete the form with errors on purpose. Does the
   error summary or first invalid field receive focus? Are required fields named?
6. **Contact form, organisation request, password reset.** Same checks as task 5.
7. **Calendar and city pages.** Is the grid navigable, are days named, can she skip it?
8. **Dialogs and menus.** Focus moves in, is trapped, Esc closes, focus returns.

## What to check on every page

- `<html lang="fi">`, a title that names the page, exactly one `h1`, no skipped levels.
- Skip link first in tab order, visible on focus, target receives focus.
- Landmarks: one `banner`, `main`, `contentinfo`; every second `nav` or region has a
  distinct label. No two landmarks with the same role and name.
- Tab order matches reading order. One tab stop per card. No keyboard trap. Focus ring
  visible (3:1).
- Every control has a name that contains its visible text. No nested interactive
  elements. No `role="link"` or `role="button"` wrapped around real links.
- A container with `role=link`, `button` or `img` hides its children from screen
  readers. Check that dates, places and status badges are not inside one.
- Every `aria-controls`, `aria-describedby`, `aria-labelledby` and `for` points to an
  id that exists.
- Dynamic changes (results, errors, saved, copied) are announced once, in a live
  region that exists before the change.
- Form errors: text next to the field, `aria-invalid`, `aria-describedby`, focus moved.
- `dl` contains only `dt`/`dd` groups. Tables have headers. Lists are lists.
- Reflow at 320 CSS px and 400% zoom without horizontal scroll. Targets 24×24 px or
  larger (WCAG 2.5.8).

## Tooling

1. Build and serve the app (see `deploy/public-app/README.md`) with a fake API, with
   `STATIC_DIR=mielenosoitukset_fi/static` so the Flask-served CSS loads.
2. Run axe-core in the page with tags `wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa`,
   `best-practice`. Zero violations is the bar. Triage third-party widget output
   (Quill toolbar) separately and say so.
3. Dump `ariaSnapshot()` and read it as Aino would.
4. Walk the Tab order for 30 stops and note every stop that is not what Aino expects.
5. Axe finds about a third of problems. The tasks above and the snapshot reading find
   the rest. A clean axe run is not a pass.

## Report format

For each finding: page, what Aino hears, the rule ID or a proposed new rule, severity
(blocker, serious, minor), and the fix. Put the report in the PR description or in the
project review folder.
