# SeriesNavigation

The dates of a recurring event, placed after the title, date, place and actions (L11). It shows *Seuraava kerta* with the next upcoming date, then *Muut ajankohdat (N)* in a collapsed `<details>`. Inside, upcoming dates come first and past ones sit in a second collapsed block, *Menneet ajankohdat (N)*.

**Source:** `SeriesNavigation` in `DemonstrationDetailPage.tsx`, styled by `.detail-series*` in `public-detail.css`.

## What the consumer supplies
`series.title` and `series.occurrences[]`, each `{id, url, date, start_time, cancelled, past}`, plus the current `id`.

## Rules
- It is a `<nav>` labelled with the series title. Each item is a real link showing the date in weight 650 and, under it, the start time or *Peruttu* in muted small text.
- The current item gets `aria-current="page"`, a `product-primary` border and a `product-primary-soft` fill. A cancelled item has a dashed border and always says *Peruttu*.
- Disclosures are native `<details>`/`<summary>`, closed by default, with 44px summaries. Items wrap onto several rows; they do not scroll sideways.
