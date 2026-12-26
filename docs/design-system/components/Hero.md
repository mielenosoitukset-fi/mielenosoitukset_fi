# Hero

The standard public page introduction is the plain `.public-page-header` heading: a left-aligned title, a muted lead and a divider below. It has no gradient, no card and no eyebrow. See *One plain page heading for public pages; /ohjeet stays as it is* in [the decisions log](../../decisions.md) (20 November 2026).

**Source:** `static/css/user-workspace.css` (`.public-page-header`). The React pages load the same rules from `static/css/public-shell.css`, which `scripts/build_public_css.py` builds.

## What the consumer supplies
- A title, an `h1.public-page-header__title`.
- One short lead, `p.public-page-header__description`.
- Both sit in `.public-page-header__content`. Optional page facts or actions go in `.public-page-header__meta` beside it.

## Rules
- The title is left-aligned in `product-text`, size `clamp(2rem, 4vw, 2.75rem)`, line height 1.1, letter spacing −0.02em. At 30rem (480px at the default text size) and narrower the size is `clamp(1.5rem, 7vw, 1.85rem)`.
- The lead is `product-text-muted`, at most 42rem wide, size 1rem, line height 1.65.
- A 1px `product-border` divider closes the heading. The heading has no background.
- **No eyebrow or kicker.** Don't add `.public-page-header__kicker` or any other label above the title.
- The organisation page keeps its own classes (`.org-hero`) but follows the same plain, left-aligned look, with the logo beside the name.

## Where a gradient hero still exists

These are not the pattern for new pages.

- **`/ohjeet`** stays as it is (maintainer decision). Its `.guide-hero` is a left-aligned, two-column dark blue gradient card with an orange glow, in the React page (`GuidesContent.tsx`, `information/en.tsx`, `public-guides.css`) and in the Flask template `ohjeet/index.html`.
- **Older Flask templates** still use the centred blue `.site-hero` (`static/css/public_hero.css`): `info.html`, `privacy.html`, `contact.html`, `cities.html`, `upcoming/translations.html`, `detail.html`, `organizations/details.html` and `organizations/fill_info.html`. `suggest_change.html` has its own blue gradient `.suggestion-hero`. These pages also have React screens, which don't use either class.

## Maintaining an existing `.site-hero`
- No eyebrow or kicker (`site-hero__eyebrow`, `today-kicker`, `cities-kicker`, `org-label`); don't add new ones.
- It has a centred `h1` in `hero-title`, one lead in `hero-lead` and optionally one or two `.hero-button` links. The main forward action gets `.primary` (white fill, `hero-on-primary` label). The background is the `hero-start` → `hero-mid` → `hero-end` gradient.
- Width is capped at `hero-max-width`, radius `site-hero-radius`, shadow `hero-shadow`. The text column is capped at `hero-copy-width`.
- All copy is white. The lead is white at 90%.
- The faint orange glow at the bottom right is the only place `product-accent` appears in it.
- Use one hero per page and never nest cards inside it.
