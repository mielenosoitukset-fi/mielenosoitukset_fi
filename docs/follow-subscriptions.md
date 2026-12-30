# Following tags and cities by e-mail (#117, #121)

Status: implemented behind switches that are all off, 29 November 2026. Not active in production.
Building both was approved by the maintainer on 29 November 2026 (including the new kind of mail).
Switching on is a separate PR and deploy after the checks below.

## What it does

A visitor gives an e-mail address and picks up to five things to follow: cities (from the city catalog)
and tags (a tag that real public events carry). After confirming from a link they get either

- **weekly** (default): one digest on Monday from 09:00 Helsinki time, listing public demonstrations in
  the current week (Monday through Sunday) that match, even if announced earlier; or
- **instant**: a batched mail when new matching demonstrations appear (next 60 days), at most one every
  6 hours and three a day. The first run only records what already exists, so subscribing never starts
  with a flood.

A digest is never one mail per demonstration. It lists at most 15 demonstrations and says how many more
there are. No match, no mail. Every mail has a one-click unsubscribe link and `List-Unsubscribe` headers.

## Parts

| Part | Where | Notes |
| --- | --- | --- |
| Signup, confirm, remove routes | Go, `go-api/follow_subscription.go` | `POST /api/follow`, `/api/follow/confirm`, `/api/follow/unsubscribe` |
| Page and link page | React, `/seuraa` | form, and `?seuranta=vahvista#t=…` / `?seuranta=peru#t=…` single-button pages |
| Tokens, confirmation mail, digests, retention | Flask, `utils/follow_subscriptions.py` and three jobs | Go has no mail sender; mail goes through `email_queue` |
| Data | collection `follow_subscriptions` | unique index on `email` |

The shared guards, rate limits, panic switch and token handling are those of the fundraising reminder
list (`docs/fundraising-reminder.md`, `docs/token-lifecycle.md`). There is no new Flask page or route.

## Data kept per address

`email` (lower case), `status`, `locale`, `frequency`, `follows` (confirmed, at most 20), `pending_follows`
and `pending_frequency` (waiting for confirmation, at most 10), `consent_at`, `consent_version`,
`created_at`, `confirmed_at` (last confirmation), hashes of the confirmation token (one, 7 days) and of
the unsubscribe tokens (up to six), `notified` (ids of demonstrations already mailed, at most 400),
`digest_sent_at` (last ten), and `events`. **No IP address, user agent or name is stored**, so there
is nothing to pseudonymise. The per-IP rate limit counter uses an HMAC bucket as in the other lists.

**Audit trace:** every write by Go or a job appends to `events` (`signup`, `follow_requested`,
`confirmation_queued`, `confirmed`, `weekly_digest`, `instant_digest`, `baseline`), the last 50 per row,
with a time and no personal data. A removal deletes the row (and the events with it).

## Flow and guards

1. **Signup.** Same guards as the other lists: same origin, JSON up to 4 KiB, unknown fields refused,
   honeypot, consent required, per-IP and per-address limits, the shared 30 per 10 minutes / 200 per day cap.
   A city must be in the catalog; a tag must exist on a public event, so only real site values ever appear
   in a mail to a typed address. The answer is the same 202 for new, pending, confirmed and rate-limited
   addresses.
2. **Adding to a confirmed address.** New follows go to `pending_follows` only and need their own
   confirmation mail. Nobody can add follows to an address they do not control. The mail names exactly
   the follows it confirms.
3. **Confirmation mail** (job every 2 minutes). Claims the row atomically, mints a random token, stores
   only its SHA-256 hash with a 7-day expiry. Confirm is one atomic step that consumes the token and moves
   the pending follows into `follows`.
4. **Digests** (job every 30 minutes). Weekly rows are claimed atomically with the ISO week key, so a
   restart or overlap cannot mail twice. Instant rows are claimed against their last claim time. A
   demonstration already mailed to an address is never listed again. Cancelled, unapproved, hidden and
   rejected demonstrations never appear.
5. **Remove.** The link opens `/seuraa?seuranta=peru#t=…` (one button, no action on load) and the
   `List-Unsubscribe-Post` header allows one-click removal. Both delete the row, so all follows of the
   address end. Removing twice answers the same.

## Retention

- Unconfirmed signups: deleted after 14 days. Waiting follows whose link expired a week ago are cleared.
- Confirmed subscriptions: until unsubscribed, but at most 24 months after the last confirmation
  (confirming new follows renews it). The confirmation mail says so. After that the address is deleted
  and can sign up again. There is no warning mail before it ends (open question).
- Job `purge_follow_subscriptions` runs daily and needs no flag.
  `python -m mielenosoitukset_fi.scripts.purge_follow_subscriptions --dry-run`.

## Switches (all off by default)

| Switch | Where | Effect |
| --- | --- | --- |
| `FOLLOW_SIGNUP: false` in `config.yaml` opts out (on by default since 29 Nov 2026; needs `GO_SUBMIT_ENABLED`) | deploy writes `FOLLOW_SIGNUP_ENABLED=true` for the Go API | the routes exist; without the unique index they stay off |
| `FOLLOW_MAILS_ENABLED=0` | Flask scheduler environment | switches confirmation mails off (on by default since 29 Nov 2026) |
| `FOLLOW_DIGEST_ENABLED=0` | Flask scheduler environment | switches digests off (on by default since 29 Nov 2026) |
| `FOLLOW_BASE_URL` | not used | links use `FUNDRAISING_REMINDER_BASE_URL` (default `https://mielenosoitukset.fi`) |

## Activation (done 29 November 2026)

Switched on by pull request, not by hand on the server:

1. `provision_public_indexes` (runs on every deploy before the workers reload) creates the unique e-mail
   index on `follow_subscriptions`. The collection is new and empty, so there is nothing to back up beyond
   the nightly archive. Revert: `db.follow_subscriptions.dropIndex("email_unique")`.
2. `FOLLOW_SIGNUP` defaults to on in `deploy/go-api/configure_environment.py`; the Go routes still answer 404
   without the index.
3. `FOLLOW_MAILS_ENABLED` and `FOLLOW_DIGEST_ENABLED` default to on in Flask. Digests go only to confirmed rows,
   so with no subscribers nothing is sent. Check before the first Monday:
   `python -m mielenosoitukset_fi.scripts.send_follow_digests --dry-run`.
4. Apache routes `GET /seuraa` to the React host; the footer links to it.

## Revert

Set `FOLLOW_SIGNUP: false` in `config.yaml` and redeploy (routes answer 404), set `FOLLOW_MAILS_ENABLED=0` and `FOLLOW_DIGEST_ENABLED=0` for the Flask scheduler, remove the `/seuraa` Apache rule, and delete the data with
`db.follow_subscriptions.drop()`. `git revert` of the PR needs no migration.

## Limits

- The mail text is Finnish only; `locale` is stored for later translation.
- A person can use up another address's per-address limit for an hour. Accepted, as for the other lists.
- Unsubscribing removes every follow of the address; changing a single follow means signing up again.
- The follow list is not in the admin signup registry yet; removal on request goes through the mail link
  or `db.follow_subscriptions.deleteOne` by a maintainer with an audit note.
