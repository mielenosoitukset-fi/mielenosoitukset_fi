# Responsive image variants for demonstration pictures (design, not run)

Owner: VELOCITY lcp-tail lane. Status: prepared for the maintainer's decision.
Nothing here has been run against production: the backfill writes production
storage and the database, so it needs the maintainer's approval first.

## Problem

Organizer uploads are stored and served at full size. Every upload path goes
through `upload_image_fileobj` in `mielenosoitukset_fi/utils/s3.py`, which
rotates by EXIF and re-encodes to JPEG quality 90 but never resizes, and sets
no `Cache-Control`. One upload on today's listing is 1,786,713 bytes at
4080×1718 and is shown about 340 CSS px wide on a phone. The same file is the
detail-page cover of one event, where the SSR lane measured a mobile LCP of
about 12.5 s in the lab (`button.detail-gallery__cover > img`, text painted
at about 0.9 s). On the listing, uploads compete for bandwidth with the first
card's picture (see `lcp-tail.md`).

No code makes thumbnails, uses `srcset` or rewrites CDN URLs today.

## Where pictures are shown

| Place | Field chosen | Rendered width | Markup today |
| --- | --- | --- | --- |
| Listing and home cards | Go `cardImage`: first non-generated of `gallery_images`, `images`, `img`, `cover_picture`, `cover_image`, then `preview_image`; sent as `cover_image` | 1 column below 768 px (about viewport − 2 rem), 2 columns to 1199 px, 3 from 1200 px (about 370 px); box `aspect-ratio: 16/9`, `object-fit: contain` | `<img src loading>` |
| Detail cover | `gallery_images`, else `img` or the manual cover | main column `minmax(0, 1fr)` beside a 260-330 px aside; `max-height: 530px` (400 px at ≤ 560 px) | `<img src loading="eager" decoding="async">` |
| og:image | `uploadedImage ?? previewImage` | crawlers | meta tag |
| Legacy Jinja (calendar, old detail) | `preview_image or img` | small | unchanged by this design |

## Variants

- Widths: 400, 800, 1200 and 1600 px, never wider than the original (no
  upscaling). Height follows the aspect ratio.
- Format: WebP quality 78 for every width, plus one JPEG at 800 px (quality
  82, progressive) as the fallback `src`. Pillow 13 (production) writes WebP;
  AVIF can be added later as another `<source>` if the production build
  reports `PIL.features.check('avif')`.
- Cards use at most the 800 px file: on a 390 px phone at DPR 3 a card needs
  about 1050 px for full sharpness, and 800 px (about DPR 2.3) is a fair trade
  for a 340 px thumbnail. The detail cover may use 1200 and 1600.
- Generated previews (`demo_preview`, 1200×630, about 60 KB) get the same
  treatment, so cards without an upload also shrink (400 and 800 WebP).

## Storage

- Originals are never rewritten, moved or deleted. Variants go under a new,
  versioned prefix derived from the original key, for example
  `DEM/v1/demo_pics-60809/w800.webp` and `DEM/v1/demo_pics-60809/w800.jpg`.
  A new encoder setting gets `v2`; `v1` stays until nothing points at it.
- Variants are uploaded with `Cache-Control: public, max-age=31536000,
  immutable` and the right `Content-Type`.
- A new collection `media_variants`, one document per original key:
  `{_id: "DEM/demo_pics-60809.jpg", status: "done", version: 1, url, width,
  height, bytes, variants: [{w, format, key, bytes}], built_at}`, where `url`
  is the original's public address. Other statuses: `pending` (queued),
  `building` (claimed, with `claimed_at`), `failed` (with `error`) and
  `removed` (taken down, see below). `attempts` counts claims, so a build
  that crashes the process still uses up an attempt. It holds only facts
  about stored files, so it can be dropped and rebuilt from storage.
  Pictures shared between events (recurring demonstrations copy cover URLs)
  are processed once.
- Keys are checked whole, with ASCII character classes, everywhere they are
  written or linked: originals `DEM/<type>-<N>.jpg` and copies
  `DEM/v1/<type>-<N>/w<width>.<webp|jpg>`. The single write helper refuses
  any other key, so no dot segment, empty segment, encoded character or
  trailing newline can reach storage.
- An upload queues its key even when a record exists: a key used again (for
  example after the id counter was restored) belongs to a new picture, so the
  old record is reset to `pending` and its copies are no longer linked until
  they are rebuilt. If the old copies were already cached by the CDN, purge
  that picture's `DEM/v1/<type>-<N>/` addresses after the rebuild.
- No index is created: readers look documents up by `_id`, and the job's
  query on `status` scans a collection of at most a few thousand documents.
  An index on `status` would be an infrastructure change for the maintainer.

## Generation

- New uploads: after `upload_image_fileobj` stores the original, it queues
  the key (`media_variants` set to `status: "pending"`); the background job
  `build_image_variants` (`background_jobs/definitions.py`, every 2 minutes,
  at most 10 originals a run) builds the variants. The upload request does
  not wait for encoding, a failure to queue is only logged and never retried
  (the upload itself keeps its storage retries), and the original stays in
  use until the copies are done.
- Each build first claims the record (`status: "building"`, `attempts` + 1,
  and a unique `claim_id`). The job claims queued records, failed ones with
  attempts left and claims older than 30 minutes (a crashed build), at most
  three attempts in all. The build checks that it still holds its claim
  before it stores each object and when it marks the record `done`; if a
  takedown or a newer claim has replaced it, it stops and writes nothing
  more (a put already under way can still land once). A document becomes
  `done` only after every object is stored, so a takedown during a build
  wins.
- The job, the backfill and the takedown use their own storage client
  (`s3_variants_client()`): 5 s to connect, 20 s between reads, 3 attempts.
  A build is at most 6 requests (read the original, store 5 copies), so even
  when every request uses all its attempts it ends within about 8 minutes,
  well inside the 30 minute claim window; a test pins that bound.
- Encoding: JPEG originals are decoded at the smallest 1/2, 1/4 or 1/8
  scale that still covers the widest copy. The pixel count to be decoded is
  checked before decoding; over 40 megapixels (the public submission cap)
  the original gets no copies, is marked failed and is never retried. Then `ImageOps.exif_transpose`, convert to RGB, and
  LANCZOS resizes from the widest copy down, each from the previous one;
  WebP `method=4`. The recorded `width` and `height` are the original's,
  upright. The copies carry no metadata: EXIF (location included), XMP and
  the colour profile are dropped. For the 4080×1718 upload, all five files
  took about 0.4 s of CPU (Pillow 11.0) before these changes: WebP
  400/800/1200/1600 = 19,442 / 64,644 / 130,400 / 213,422 bytes, JPEG 800 =
  82,558 bytes.

## Backfill

`scripts/backfill_image_variants.py`, dry run by default:

- Runs only between 23:00 and 06:00 Helsinki time, the dry run included,
  because it reads every public event. It prints the database, bucket and
  CDN it uses before reading anything. It does not start the web app, so no
  email worker, scheduler or rate limiter runs in its process, and it exits
  when done.
- Collects distinct cdn2 `DEM/*.jpg` URLs of public events only (approved,
  not hidden, not rejected: the API's rule) from `demonstrations` and
  `recu_demos` fields `img`, `cover_picture`, `cover_image`,
  `images`, `gallery_images` and `preview_image` (split on newlines, as the
  API does).
- Reads storage once: a paged listing of `DEM/` gives every original's
  size and every stored variant.
- Skips a key when `media_variants` records it as done for the current
  version and every recorded variant is in the listing, or as removed, so it
  can be stopped and rerun at any point.
- Without `--apply` (the default) it prints: originals referenced (and how
  many by upcoming events), originals missing from storage, already done, to
  process, counts by original size (under 200 KB, 200 KB-1 MB, over 1 MB),
  original bytes to read and the most objects it would write. It writes
  nothing.
- `--apply` asks for the database name to be typed, then writes only keys
  under `DEM/v1/` (the single write helper refuses any other key) and upserts
  `media_variants`. Upcoming events' pictures go first. It lowers its own
  priority, and stops at 06:00 or as soon as the stop file exists
  (`--stop-file`, by default `backfill_image_variants.stop` in the system
  temporary directory). Options: `--limit`, `--rate` (default 0.5 originals
  a second) and `--retry-failed`. Originals that failed on every attempt are
  counted and skipped by default; `--retry-failed` tries them once more.
- Expected scale from a sample: of the first 100 upcoming listing cards on
  2026-12-11, 5 had uploads (1.79 MB, 428 KB, 236 KB, 153 KB and 178 KB) and 99 had generated previews. The real counts come from the dry
  run.

## Front end and API

- The Go listing and home card endpoints add
  `cover_variants: {width, height, webp: [{url, w}], jpeg: {url, w}}` to a
  card, from one `$in` lookup on `media_variants` per page
  (`go-api/card_variants.go`). Only a `done` document of the current version
  whose `url` is exactly the card's `cover_image` counts, so a copy that is
  not stored yet is never linked (cdn2 would cache the miss), and only copy
  keys of that same picture, with the recorded width and format, are linked.
  Without one the card is as today, and a failed lookup leaves the cards as
  they are. The field is documented in
  [the public API notes](../../go-public-api.md).
- `CardImage` renders `<picture style="display: contents">` (the img stays
  the flex item the card styles size) with a WebP `<source srcset sizes>` of
  the copies up to 800 px and an `<img src=jpeg800 width height>`, keeping
  `loading` and `fetchPriority`. If a copy fails, the original is tried, then
  the remaining candidates. Card `sizes`:
  `(min-width: 1200px) 370px, (min-width: 768px) calc(50vw - 3rem), calc(100vw - 2rem)`.
- The detail cover is not wired yet: its payload is assembled outside the
  card endpoints and the SSR lane owns its markup. It can use the same record
  with widths up to 1600 and `sizes="(min-width: 1100px) 760px, 100vw"` (to
  be checked against the final detail layout), plus `fetchpriority="high"`.
- `width` and `height` give the browser the aspect ratio before the file
  arrives, which also helps the CLS lane.
- og:image keeps the original (crawlers expect JPEG at 1200 px or more).

## Measured and expected gain

- Bytes for today's four listing uploads: originals 1,786,713 + 427,612 +
  236,259 + 153,168 = 2,603,752 bytes; 800 px JPEG copies 114,038 + 103,994
  + 138,671 + 86,964 = 443,667 bytes (−83 %). The 800 px WebP of the
  largest one is 64,644 bytes (−96 % against the original).
- Listing lab (local mirror, see `lcp-tail.md`). On 11 Dec the first two cards had generated previews, and
  copies of the uploads further down did not change the first card's LCP
  (−8 ms mobile, −28 ms at 400k). With the 1.79 MB upload as the first card
  (eager, high priority), LCP p50 in ms, n=15:

  | First card picture | mobile p50 | Δ median (95% CI), label | 400k p50 | Δ median (95% CI), label |
  | --- | ---: | --- | ---: | --- |
  | original upload, 1,786,713 B | 14624 PROVISIONAL | | 61704 VALID | |
  | 800 px JPEG, 114,038 B | 4900 | −9724 (−9736, −9720) PROVISIONAL | 15524 | −46180 (−46208, −46148) VALID |
  | 800 px WebP, 64,644 B (this design) | 3764 | −10860 (−10868, −10856) PROVISIONAL | 11496 | −50208 (−50256, −50196) VALID |

  Labels as defined in `lcp-tail.md`: the mobile cells are PROVISIONAL, the
  400k cells VALID (one of the 15 JPEG runs is PROVISIONAL). The lab JPEG
  copy came from another encoder; the fallback this
  design makes is 82,558 bytes, so its effect would be a little larger. At
  400k the original upload's LCP of 61.7 s is above the 60 s ceiling at which
  RUM ingest rejects a sample, so loads like it are missing from the field
  numbers until the overflow bucket of PR #1631 is deployed.

  So the copies matter on the days an upload is the first card, which is the
  case the field tail cannot rule out.
- Detail cover with the 1.79 MB upload: a 390 px phone at DPR 3 would pick
  the 1200 px WebP, 130,400 bytes (−93 %). At 1.6 Mbit/s that removes about
  8.3 s of transfer. The SSR lane measured this cover at p50 12,492 ms with
  the detail page server-rendered (mobile, n=15, provisional), against a
  transfer floor of 12.0 s, while the text paints at 944 ms. Its A/B with the
  800 px JPEG copy waits for a dedicated lab host; the expected result is
  roughly 4 s.

## Rollback

- Front end and API: revert the pull request; pages go back to the single
  `src`.
- Storage: the variants are new objects under `DEM/v1/`. Removing them is a
  listed, prefix-scoped delete (list first, compare the count with
  `media_variants`); originals are never touched, so there is nothing to
  restore.
- Database: `media_variants` is a new collection; dropping it restores the
  previous state. No existing document is modified. Dropping it also forgets
  which pictures were taken down, so a later backfill would build their
  copies again: keep the `removed` records (export them first) or take those
  pictures down again before any backfill.

## Taking down one picture's copies

For a picture whose copies must stop being served (a takedown request, a
wrong or broken copy). This removes the copies only; removing the original is
a separate decision. If the picture itself is the problem, take it off the
event first (remove or replace it in the admin), otherwise the event keeps
pointing at the original.

1. Dry run on the app host, at any time; it changes nothing:
   `sudo -u www-data env PYTHONPATH=. python3 scripts/remove_image_variants.py <key or CDN address>`.
   It prints the database, the bucket, the record's status and the copies
   stored under `DEM/v1/<type>-<N>/`. Anything else under that prefix is
   listed as left alone.
2. Run it again with `--apply` and type the database name. In this order, it:
   - sets the record to `removed`, so the API stops linking the copies and
     neither the job nor the backfill rebuilds them. If a build of this
     picture holds the record (a claim younger than 30 minutes) it changes
     and deletes nothing and exits with code 5: wait a minute and run it
     again. A build stores its copies before it marks the record done, so a
     fresh claim is never flipped under a running build;
   - only then lists the copies, so none stored by a finished build is
     missed, and deletes each one (each checked again to be a copy of this
     picture, never the original);
   - lists again. This second listing catches only copies stored between
     the two listings: if it finds any, the script exits with code 6; run it
     again and purge those too;
   - prints the copy addresses to purge from the CDN.
   A claim older than 30 minutes is taken over, because a build that old has
   probably crashed. If that build is in fact still running (slow storage),
   it stops at its next check, but a copy it was storing at that moment can
   land after both listings. The script says so and exits with code 7.
3. Purge those addresses from the CDN.
4. Wait about 30 minutes for the API's caches to stop linking the copies: in
   the Go process up to 2 minutes for lists and the home page (10 and 15
   minutes only while the database is failing), then 5 minutes in Redis and
   Cloudflare, then 60 seconds in browsers. The `media_variants` change does
   not clear these caches early. Meanwhile a card that still links a
   deleted copy falls back to the original.
5. Run the dry run again. It should show the record as `removed` and no
   copies. If it still lists copies, run step 2 again and purge those too.
   After exit code 7, repeat this step once more later, after the old build
   could have ended (30 minutes).

The copies are deleted right away rather than after the wait, so a takedown
does not keep them served for half an hour; the card fallback covers the
pages still cached. A new upload under the same key resets the record and
builds new copies; purge the picture's `DEM/v1/<type>-<N>/` addresses again
after that.

To undo a takedown (bring the copies back), re-queue the picture:
`image_variants.queue(db, "DEM/<type>-<N>.jpg")` resets the `removed` record
to `pending`, and the job rebuilds the copies within a few minutes. The
backfill never does this by itself.

## Found while reading, not part of this design

Covers uploaded through the admin edit form and the recurring-demonstration
form are stored under the `demo_preview` key prefix
(`admin_demo_bp.py` about line 5028, `admin_recu_demo_bp.py` about line 743).
`isGeneratedPreview` and Go `generatedPreview` treat any `/demo_preview-` URL
as a generated preview, so such a cover loses priority on cards and
og:image, and the detail page's manual-cover rule hides it. That is a
separate bug for the listing or detail owner.
