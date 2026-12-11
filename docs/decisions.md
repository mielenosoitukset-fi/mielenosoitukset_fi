# Decisions log

Maintainer decisions and the reasoning behind them, so that people and agents do
not have to rediscover them from chat history or old PRs. Read this before
starting work. When the maintainer decides something new, add it here in the same
PR that implements it, newest first within each section. Keep each entry short:
the decision, why it was made, where it lives, and anything still open.

Related standing rules live in [AGENTS.md](../AGENTS.md),
[the development workflow](development-workflow.md) and
[the design system](design-system/README.md).

## Process and approvals

- **AI precheck of new demonstrations (2026-12-11, maintainer asked; no time to read every demo).** The `ai_precheck_demos` job (every 3 minutes) lets Claude read each new demonstration that waits for a decision and returns only a fixed verdict (`approve`, `review` or `reject`), fixed flags and a short Finnish reason. It can advise approve, review or reject (also for "misleading", hateful or vandalising content); a reject is only a suggestion shown to the moderator, and only approve is ever acted on. The precheck covers new demonstrations, demonstration edit suggestions, error reports, organisation edit suggestions and cancellation requests (not support tickets: mail bodies are not sent to a third party). Auto mode acts on new demonstrations only. A banner at the top of the case shows the suggestion (2026-12-11, maintainer: show also the bad and misleading findings, review all case types, test on historical data). `scripts/ai_precheck_backtest.py` dry-runs the model on past human decisions without writing. The reasoning goes to the case history ("Tekoälyn esitarkastus"), the demonstration audit log and `ai_precheck_runs` (model, prompt version, flags, cost, outcome). Notes are on by default (`DEMO_AI_PRECHECK_MODE: notes`; `off` reverts). Mode `auto` also approves through the one decision service, marked as made by AI, only when the model says approve with high confidence and no flags, the city is in `DEMO_AI_PRECHECK_AUTO_CITIES` (default Helsinki), the date is in the future, no Johtoryhmä block, no duplicate suspect and the case is not escalated. Other cities get notes only. The listing is untrusted text: anything outside the schema counts as `review`, and no e-mail addresses (any text value is masked, and contact keys are dropped), names, IP addresses or user agents of submitters go to the model. The title, description, address, organiser names and websites of the listing do go to Anthropic as a processor (they are published content once approved); the privacy notice names providers only generically, so whether it needs a specific line is open. A hard monthly spend cap (`DEMO_AI_PRECHECK_MONTHLY_CAP_USD`, default 40) and a daily call cap stop calls; at the cap or on an API error people decide as before. `shadow_report` and `backtest` in `utils/demo_ai_precheck.py` compare the AI with human decisions; auto mode is switched on once they show no false approvals. Verified organisations still go through the same check. Needs `ANTHROPIC_API_KEY` in the server config.

- **Org invitations create accounts for new people (2026-11-29, maintainer approved the mail).** An invitation to an address with no account carries a single-use link (7 days, only its SHA-256 hash stored, bound to the invited address). Opening it creates nothing; registering with that address creates the confirmed account and the membership together, with the role the invitation carried behind the role check. `org_admin` follows from the membership, never from the invite. On by default (`ORG_INVITE_ACCOUNT_CREATION_ENABLED`, switch off in config.yaml). Why: invitees without an account could not accept (#387). See `utils/invite_tokens.py`.

- **Admin account deletions are soft deletes that OT reviews (2026-11-24, maintainer).** An admin deleting a user closes the account (disabled, hidden, sessions and keys ended, data kept) and opens a Hallinto review; OT decides to erase it or restore it, and a separate review asks whether it was necessary for that admin to act. Users deleting their own account and erasure requests stay instant. Why: erasing an account is the heaviest admin action on a user, so it needs a case, a decision and a trace, like role removal. Behind `ACCOUNT_DELETION_IN_HALLINTO` until Hallinto's forms are live. See [account-deletion-review.md](account-deletion-review.md).

- **Demo geocoding must not write stale moderation state (2026-11-15).** Detail-page
  geocoding persists only coordinates and `last_modified`, atomically, and only
  when the stored coordinate snapshot still matches what the request loaded.
  Model construction/loading does not persist normalization by default; any
  normalization write must be explicit. This prevents a delayed geocode or
  normalization save from undoing a concurrent email moderation decision. See
  issue #1172.

- **Finnish language skill (2026-11-15).** The maintainer requires agents to use
  `suomi-finnish` for Finnish writing, editing and review across public/admin UI,
  emails and documentation. Load its relevant references; install it or read
  its source when the harness does not expose it. Repository entry point:
  `AGENTS.md`; skill source: https://github.com/akunikkola/suomi-finnish-skill.

- **Verified production revisions, native coalescing (2026-11-13).** The maintainer
  approved retaining queue 8/8, ALLGREEN, minimum 1 and wait 0 while hardening
  deployments. One active production run finishes; native single-pending
  concurrency coalesces bursts without a scheduler. Reuse trusted full Tests
  evidence for the exact SHA instead of rerunning it on main pushes. Publish
  immutable artifacts once, and deploy Flask, Go, React and routing in one locked
  transaction. Preserve health checks, monotonic successful-release identification
  and visible failures. Normal deployment checks migration readiness; pending
  data changes require a separately approved migration procedure under the lock.
  The worker marker prevents parallel startup migrations. No destructive migration
  or database rollback is authorized by this pipeline change.

- **GitHub handles the merge backlog (2026-11-13).** For 20–40 independent PRs,
  agents arm auto-merge as each is ready and continue other work. Do not serialize
  them by watching each merge. GitHub owns waiting and order; agents intervene for
  failed checks, conflicts and review feedback. A lone PR keeps minimum 1 and
  wait 0, with required queue tests intact. Dependent PRs enter only after the
  parent merges and their base is `main`. This avoids an AI traffic-police role
  without weakening protections.

- **Size the merge queue for 40 waiting pull requests (2026-11-13).** Raise both
  `max_entries_to_build` and `max_entries_to_merge` from 3 to 8. Keep MERGE,
  ALLGREEN, minimum 1, wait 0 and the 60-minute timeout. With roughly 13-minute
  checks, 40 ready PRs need about 14 waves at concurrency 3 (over three hours)
  versus 5 waves at concurrency 8 (about 65 minutes), assuming full utilization
  and no failures. These are parallel waves, not five total CI runs: ALLGREEN
  still checks each entry. Merge size is a separate limit. A failed entry
  invalidates later groups that include it, so do not go higher without evidence. The script exposes both limits as
  CLI flags and preserves every other rule, condition and bypass actor. Roll back
  by setting both flags to 3 after reviewing `--dry-run`.

- **Agents arm auto-merge (2026-11-13).** Auto-merge is enabled on the repository, so
  a session should run `gh pr merge --auto --merge` on a pull request whose checks are
  running and end, instead of watching CI and spending tokens on it. It bypasses
  nothing: the required checks, review threads and the merge queue still decide, and an
  armed pull request is enqueued when they pass. Do not arm a draft, or a pull request
  whose conflicts are unresolved.
- **Stack dependent work with `gh stack` (2026-11-13).** When a pull request depends on
  another that has not merged, agents build a stack with the installed `github/gh-stack`
  extension and merge it from the bottom, instead of chaining branches by hand and
  re-targeting them one by one. Merges still go through the queue.
- **Merge queue on `main` (2026-11-13).** Enabled after the move to the organization:
  merge commits, ALLGREEN, at most 3 entries built and merged, minimum 1, no grouping
  wait, 60-minute check timeout; `python-tests` runs on `merge_group`. Auto-merge stays
  allowed, so an armed pull request is enqueued instead of merging directly. The
  green/yellow/red traffic-light routine is retired because the queue serialises merges
  and rebuilds groups. Settings and rollback are in
  [github-organization-migration.md](github-organization-migration.md).
- **Repository ownership moves to the `mielenosoitukset-fi` organization (2026-11-13).**
  The canonical URL is https://github.com/mielenosoitukset-fi/mielenosoitukset_fi/;
  the old `botsarefuture/mielenosoitukset_fi` links and remotes keep working through
  GitHub's redirect. `python-tests` now also runs on `merge_group` so it can stay the
  required check once the merge queue is switched on. Deployment hosts, credentials,
  paths and environment variables are unchanged. The reference audit, the external and
  server-side follow-ups and the post-transfer checks are in
  [github-organization-migration.md](github-organization-migration.md).
  Merge queue: prepared but off. The intended settings (merge commits, ALLGREEN,
  batches of 3) and the script that applies them only after explicit approval are
  in that document.
- **Changelog notes (2026-11-12).** New user-facing changes use separate files in
  `changelog.d/` to avoid pull requests conflicting in `CHANGELOG.md`. Render the
  notes with the existing history using `scripts/render_changelog.py`; release
  numbering and publication remain open.
- **Merging (2026-11-11).** The maintainer approves merging and deploying once the
  required tests pass, plus an independent visual SHIP for UI changes. No separate
  question is needed per PR.
- **Production changes need a revert path (2026-11-11).** Production data,
  permission and operations changes are approved when they can be undone. Before the
  change, take a backup or record the prior state. Report where the backup is and how
  to revert. Anything without a revert path (permanent deletes without an export,
  real emails to real people) still needs an explicit yes.
- **Review threads block merging (historical; auto-merge policy superseded 2026-11-13).** The `main` ruleset requires every review thread
  to be resolved and the `python-tests` check to pass. Auto-merge is turned off.
  Resolve bot review threads by fixing the issue, or by replying with the reason it
  does not apply.
- **CI runner choice.** The repository variable `MOSO_CI_RUNS_ON` decides where
  same-repository CI runs. Pull requests from forks always run on GitHub-hosted
  runners, because the repository is public.
- **Questions to the maintainer** are asked as a numbered list, with a suggested
  answer under each question.

## Authentication and sessions

- **Isolated Hallinto issuer and browser revocation (2026-11-19).** Approved
  to build and test with synthetic accounts. Keep the issuer under the
  existing Flask account origin so sign-in and passkey ceremonies stay there.
  Bind the Hallinto session to a per-login owner marker so ordinary sign-out
  revokes that browser and account-wide security changes still apply. Live
  routes, data provisioning and production activation retain their own
  approval gates. See [Hallinto owner markers](hallinto-owner-markers.md).

- **Auth bridge: Go and React ask Flask who is signed in (2026-11-12).** The
  maintainer approved starting the move of authentication towards React and Go,
  keeping login on Flask if possible. Chosen after comparing four options: Go asks
  Flask's read-only `/api/session` (with an optional ≤5 s cache, default off).
  Rejected: validating the cookie in Go and Flask-minted tokens (revocation
  through `auth_epoch`, suspension and password resets would lag or be
  reimplemented), and full auth in Go (no rollback). Two off-by-default flags,
  `AUTH_BRIDGE_SCOPES` (Flask) and `AUTH_BRIDGE_ENABLED` (Go); rollback is removing
  either. Login, MFA and password pages are not moved; that needs a new approval.
  Details and the evidence: [auth-bridge.md](auth-bridge.md).
- **Signing out is a POST with a token (2026-11-13).** Sign-out was a plain GET
  link, so a prefetch, crawler or stray hover could end a session (the Apache log
  showed single and triple `GET /users/auth/logout` requests). Now a GET only shows
  a confirmation page (and answers 204 to prefetch/prerender), and only a POST with a
  stateless signed token tied to the account signs out. The account menu opens on
  click or keyboard, not hover. The token is not single-use and not bound to the
  session cookie (stateless by design; it only needs to be unguessable for an
  attacker page, and the worst case is a forced sign-out); it expires after 12 h and
  an expired or wrong one sends the visitor to the confirmation page. After a
  failed server read is confirmed through the bridge the menu has no token and
  links to that confirmation page. Revert: restore the old route in
  `users/BPs/auth.py`; no data changes.
- **A failed session read is "unknown", not "signed out" (2026-11-13).** The React
  host marks a visitor whose cookie it could not read as `unverified`; the page asks
  the bridge and shows an error with retry instead of a sign-in prompt. Known edges:
  `unverified` is set for any failed read with a cookie, and the campaign and
  fundraising pages still treat an unverified visitor as a guest and redirect
  (reviewer findings 3 and 4 on #1145); fix them if they show up in practice.
- **Anonymous organization flash message (2026-11-12).** Shown through the bridge:
  an anonymous visitor only learns that a message is waiting, nothing about
  memberships.

## Public site

- **Related demonstrations are linked by an admin, not guessed (2026-12-11, maintainer asked).** Two demonstrations that are practically the same event (for example one occurrence of a recurring series and a standalone listing of the same march) can be linked in the Flask admin command center ("Liittyy mielenosoitukseen"). The link is a symmetric `related_demos` ObjectId list on both documents, at most 10 per demonstration, and every change leaves a history snapshot and audit row on both. Both public pages show "Liittyy mielenosoitukseen: X" from `GET /api/demonstrations/{id}/related`, which reads titles at request time and returns only public targets. On from day one; no backfill and no production data was linked by the change itself. Other tools (such as moderation suggestions) may reuse the same field. See `go-api/related.go`, `utils/related_demos.py`.

- **Finnish wording review (2026-11-14).** The maintainer requested an inventory
  and tracked language review of all public and regular-user UI, followed by
  user emails; admin is excluded. Changes concern text only, preserving layout,
  styling and behavior. Track source coverage and proposed replacements in
  `finnish-copy-inventory.md` and `finnish-copy-audit.md`. Backlog FI-COPY-02
  records the requested Claude workflow: use `gpt-6.1-sol`, when available,
  to check Finnish before merging. The routine is
  [finnish-premerge-review.md](finnish-premerge-review.md): admin excluded, user
  emails only after the UI pass, an unavailable model is never a pass, and it is
  not a required check.

- **React plus Go only (1 November 2026).** See AGENTS.md: there is no new Flask
  public surface, and the target is a standalone React app by January 2027.
- **Copy is Finnish-only.** New strings go in the TypeScript catalog
  (`frontend/src/app/i18n.ts`) and URLs in `config.urls`. English and Swedish are
  left to human translators; the catalog falls back to Finnish until then.
- **No icons in page headings.** Icons go beside labels, tiles and cards. Cancel
  buttons use the danger style.
- **`/developer` waits for a session scope (2026-11-12).** The pages are per-user and
  private, so React needs a new signed-in read; proposal in
  [developer-react-proposal.md](developer-react-proposal.md). `/download_material/<id>`
  stays in Flask as a download redirect.
- **Home page continuation (2026-11-12).** The Pride banner after the event grid was
  mistaken for "more events", so it now follows a continuation of the listing (#1098).
  Open: research suggests replacing the scroll auto-load with "Tänään" and
  "Viikonloppuna" shortcut chips and one clear button into `/demonstrations`.

## City admins

- **Target of at least two city admins per city, never enforced (2026-11-11).**
  Coverage counts distinct active accounts whose unrevoked city grant includes
  `ACCEPT_DEMO`, the same rule as `active_city_admins_for_city`.
- **Helsinki is moderated by the national admin team (2026-11-11).** Helsinki has a
  very large amount of activism and a small, fragmented scene in which people in
  different organisations may not cooperate because of conflicts. A local admin
  could therefore not review everyone's events neutrally. Helsinki shows
  "Valtakunnallinen tiimi", never recruits, and does not accept applications. The
  list is hardcoded in `admin_city_bp.py`, `go-api/city_admin_status.go` and
  `frontend/src/app/city-admin-route.ts`. Open: make it a `city_settings` flag if
  another city needs the same treatment.
  The public React city page shows the "Valtakunnallinen tiimi" note for the `national`
  band (2026-11-12), with no recruiting link; copy lives in `i18n.ts` `cityAdmin`.
- **The `/cities` list keeps its rule (2026-11-11).** It shows places that have had
  or will have demonstrations, plus enabled cities. Enabling a city used to be a
  workaround for appointing a city admin. The accounts dashboard can create a city
  admin for any of the 309 cities, and saving enables the city.
- **Public recruiting note (2026-11-11).** City pages with no city admin, or only one,
  invite visitors to help. A city without an admin says the national team reviews its
  events. Only a coverage band (`none`, `single`, `team`, `national`) is public, never
  names or counts.
- **Applications cover every city (2026-11-12).** The application form offers all
  catalog cities except Helsinki, whether or not they have demonstrations or are
  enabled; the Go handler already accepted any catalog key. The `/cities` list rule
  is unchanged. The form groups cities by coverage band under "Tarvitsemme adminia"
  (`none`), "Tarvitsemme lisää admineja" (`single`) and "Admintiimi on jo olemassa"
  (`team`), so applicants see where help is needed. Go serves all bands in one
  cached read, `GET /api/cities/admin-status`; still only the band, never names or
  counts.
  Cities with a full team stay selectable: backups are needed and admins rotate.
- **Applications (2026-11-11, #1091).** Signed-in users with a confirmed account
  apply at `/kaupunkiadmin`.
  - Go stores the application. A Flask job turns it into a `city_admin_application`
    case and notifies the national team in the inbox.
  - Local admins of the same cities can read and comment, but only global admins
    decide. Approving never grants rights; the role is granted in the accounts
    dashboard.
  - A user can have only one open application.
  - Retention and privacy notice: see the entry after this one.
  - **Unique index against simultaneous submissions (proposed, awaiting maintainer
    approval).** Partial unique index on `user_id` for open applications; a
    duplicate key returns 409 `APPLY_OPEN_EXISTS`. Not created yet. Details, the
    pre-check script and rollback are in
    [city-admin-applications.md](city-admin-applications.md#duplicate-submissions-proposed-awaiting-maintainer-approval).
- **Application retention and privacy notice (2026-11-12, approved by the
  maintainer 2026-11-12).** Open applications are kept until decided. After a
  decision, the free text (`about`, `activism`, `references`, `consent_at`) is erased
  from declined and withdrawn applications after 90 days and from approved ones after
  365 days. The row stays with user, cities, status and dates, so the one-open-
  application rule and the applicant's status list keep working. The erasing job
  `purge_city_admin_applications` (daily) does nothing unless
  `CITY_ADMIN_APPLICATION_RETENTION_ENABLED` is set; it ships off. The Finnish
  notice is shown on the form (`cityAdminApplyCopy.privacy*` in `i18n.ts`), and the
  numbers there must match `RETENTION_DAYS`. The flag may be switched on after a
  backup of `city_admin_applications`, with the dry-run count checked first. The
  same numbers are stated in `PrivacyContent.tsx` (`/privacy`, data list and
  retention section); change all three places together.
- **Case access (2026-11-11).** City admins' grants include `LIST_CASES`,
  `VIEW_CASE` and `EDIT_CASE`. The 2026-11-11 update is tagged
  `case_access_granted_for: issue-778`, so it can be reverted in one update.

## Preview images

- **New generated design (2026-11-11, #1090).** Generated previews are 1200×630 and
  use the site's brand style. An organizer's own uploaded picture is preferred over
  the generated one (#1092). All existing previews were regenerated, with a backup
  and a restore script kept on the production host. Old CDN objects are never
  overwritten.
- **Organizer design templates (PREVIEW-02, backlog).** Organizers can upload their
  own templates, saved in the organization panel and reused for recurring
  demonstrations. Admins can upload them for a specific series. See `TODO.md`.

## Operations

- **Recover page identity from available Apache logs (2026-11-16).** The maintainer
  requested a historical recount after generic pages had been combined into
  "Muu sivu". Known fixed routes now get distinct page IDs. Because origin
  requests cannot recreate browser pageviews exactly, recovered counts are
  displayed separately and never replace/add to existing analytics totals.
  Import is manual, backed up and reversible; production execution remains
  unverified after SSH stopped responding and further connections were prohibited.
  Procedure: [analytics-page-recovery.md](analytics-page-recovery.md).

- **Backups (2026-11-11).** A nightly core dump skips `super_audit_logs` and
  `admin_logs`, which are most of the database. A weekly full dump includes them.
  The Mongo tools authenticate the same way PyMongo does. Restoring from a backup
  is still unproven until the recovery drill (OPS-02) is done. Open: an off-site
  copy and its encryption key holder, and the alert channel. See
  [backups.md](backups.md).
- **Heavy database jobs make the Go API's startup fragile (2026-11-11).** A full
  dump loaded the database enough that a Go API restart failed its startup database
  check, causing about 35 seconds of 503s. Do not restart the public services while
  a full dump or another heavy database job runs.
- **Never run a dump by hand (2026-11-17).** A manual core dump during the day saturated the database network and the public API answered 503 (the lockdown gate fails closed when reads time out). Runbooks use the newest nightly core archive (02:32 UTC timer) as the backup and copy `config.yaml` and the environment file only; restart the public services only when no dump process is running (`pgrep -a mongodump`).
- **Analytics beacons (2026-11-11).** `POST /api/analytics/event` is served by Go,
  with `SITE_ANALYTICS_ENABLED=true` matching Flask. Pageviews and vitals stay in
  Flask. Roll back by removing the routing rule.

- **Hash developer app `client_secret` last (2026-11-13).** Flask and Go both store
  `client_secret` in plaintext; token secrets are already hashed. The maintainer
  pre-approved hashing it (a `client_secret_hash` marker, Flask and Go changed together,
  existing apps rotate) but only after everything else has moved to React and the Flask
  templates are retired. Needs a backup and an independent reviewer SHIP at that time.

## Fundraising page

- **Pre-launch mode (2026-11-13).** `/keräys` is public without login or campaign publication and is not linked from anywhere (no nav, footer, sitemap or front page; the existing link on `/kampanja/` shows only once the campaign is published). Until Helsinki's date reaches `start_date` it shows "Pienkeräys aukeaa", hides IBAN/BIC and payment links (in the page, the embedded bootstrap and `GET /api/fundraising/details`) and is `noindex, follow`. The opening day is the existing `start_date`, so no extra hardcoded instant. The account block needs `details_confirmed`, `publication_state: active`, organiser and recipient to be filled in; nothing is invented.
- **Opening reminder signup (2026-11-13, approved by the maintainer 2026-11-13).** Visitors may give their e-mail address on the pre-launch page to get one reminder when the collection opens (16.11.2026 00:00 Helsinki). Legal basis is consent; purpose is limited to that one reminder (plus one results message if an optional separate box is ticked, which is not implemented). Double opt-in with a 7-day single-use token stored hashed; data is only the address, consent time, consent text version and language. Deleted 30 days after the collection ends (17.3.2027), unconfirmed signups after two weeks, and at once through the link in any mail. Go stores signups, Flask mints tokens and sends through the e-mail queue. The reminder is queued once, only inside the send window and only with a separate approval flag; the first real bulk send needs the maintainer's go. Everything ships off. Details, switches, activation and revert: [fundraising-reminder.md](fundraising-reminder.md). The notice is in `PrivacyContent.tsx` and the form copy in `fundraising-reminder.ts`; change them together.

## Banner carriers on the Pride page

- **Call for banner carriers (2026-11-13).** The maintainer approved the mockup and collecting signups in principle. The goal is that every Pride in Finland has a Mielenosoitukset.fi banner, so the page calls for carriers ("Tarvitsemme banderollin kantajia jokaiseen Prideen"; "banderollin" added 2026-11-16 after the maintainer asked for better Finnish, since "kantajia" alone did not say what is carried). Signing up promises nothing binding, can be cancelled, and details are agreed later. The page names no events, dates, banner totals or per-event amounts. The form asks for first name or nickname, email, optional area, optional Pride, optional note and consent; no phone number, no address. Part 1 is the screen behind `pride_banner.json` (`volunteer_form`, off). Part 2 reuses the fundraising reminder system (#1146) as a second list type `banner_volunteer`: double opt-in, one-click removal and deletion after the Pride season unless re-consented. It starts after #1146 is on main and needs a separate security/privacy reviewer SHIP. The visual gate for Part 1 is a separate reviewer SHIP.
- **Banner carrier signup storage (2026-11-13).** Part 2 stores the signups as a second list on the fundraising reminder system (collection `pride_banner_volunteers`, own routes under `/api/pride-banner/volunteer`), not a second system: same guards, hashed single-use tokens, double opt-in and one-click removal. The only mail is the confirmation, and it never repeats text from the form. Contacting carriers is manual from a read-only CSV export. All data is deleted from 31.10.2027, after the Pride season, unless a later `retain_until` is set by a new explicit consent; unconfirmed signups go after two weeks. Everything ships off; activation needs the maintainer's go (`docs/pride-banner-volunteers.md`) and the privacy/security reviewer SHIP before merge.
## Fundraising bar

- **Slim bar above the header, off by default (2026-11-13).** The maintainer chose the cream look with an orange edge and no pill. It is controlled by `show_bar` in the fundraising configuration, takes its dates from the same configuration (shown dates, so the opening can be announced before confirmation), hides after the end date and on `/keräys`, and replaces the header link. Setting `show_bar` is the first public link to `/keräys` (pre-launch mode otherwise links it from nowhere), so it is the launch switch and is not gated by campaign publication. Dismissal lasts 7 days and ends early at a milestone. The bar never says what leftover funds do: the permit's primary use is the marketing campaign and the service's running costs, and leftovers go to shared demonstration equipment.

## Campaign page

- **Campaign page follows mockup v2.2 (2026-11-13).** The maintainer approved the mockup after several review rounds; copy, order and states are not redesigned. Dates and phase come from the fundraising configuration (see [campaign-page.md](campaign-page.md)); the Helsinki date picks the timeline dot, the donate slot and, from 16.11.2026, moves "Tietoa keräyksestä" above "Mistä on kyse". The page keeps the campaign publication gate. The mockup has no newsletter block, so the page no longer has one. The opening interest form and the volunteer form's new data model ship as separate pull requests.
- **Volunteer form data model (2026-11-16).** The maintainer approved the mockup's model: no phone number, role chips (`stickers`, `pride_banner`, `events`, `communications`), an optional area only when stickers are chosen, an optional note, no postal address. `POST /kampanja/api/volunteers` ignores unknown keys (so an old client's phone number is never stored) and rejects unknown roles and over-long values. Older documents keep their phone number and have no `roles` or `area`; readers treat the new fields as optional. Confirmation by e-mail is unchanged (token valid one day). Hardening after the security review: at most 5 signups per client and 2 per address per hour (hashed keys kept one hour; a repeat address silently gets no second mail), the link token is stored only as a hash, unconfirmed signups are purged a week after their link expires (on the next signup), CSV cells starting like a formula are escaped, format characters are stripped from free text. Retention decided by the maintainer (16.11.2026): volunteer signups are deleted after 31.5.2027. The daily job `purge_campaign_volunteers` (`python -m mielenosoitukset_fi.scripts.purge_campaign_volunteers --dry-run`) deletes all volunteer documents from 1.6.2027 00:00 Helsinki and does nothing earlier; it only deletes.
- **Opening interest form UI behind a flag (2026-11-16).** The form is built from the approved mockup and stays off (`opening_interest_form: false` in `fundraising.json`). Until the backend (double opt-in, reminder system list type) exists, submitting validates and then says nothing was sent. The ticket-willingness bands are the only euro amounts on the page.
- **Opening interest backend on the reminder system (2026-11-16).** The avajaiset interest form is a third list on the fundraising reminder system (after the reminder and the Pride banner carriers): Go routes `POST /api/campaign-opening/interest` (+ `/confirm`, `/unsubscribe`), collection `campaign_opening_interest`, double opt-in with hashed one-time tokens, one-click removal, Flask mails. Fields: e-mail, optional city, optional willingness to pay and price band, consent time and version; no name, IP or phone. Unconfirmed rows are deleted after two weeks, everything on 13.3.2027 (a week after the opening; the consent text promises deletion after the opening). Everything ships off: `OPENING_INTEREST_SIGNUP` (Go), `OPENING_INTEREST_MAILS_ENABLED` (Flask), `opening_interest_form` (UI), the Apache rule and the unique index each need the maintainer's go. Details: [campaign-opening-interest.md](campaign-opening-interest.md).
- **Opening interest form activated (2026-11-17).** On the maintainer's go the backend was switched on in production: unique index `email_unique` on `campaign_opening_interest`, `OPENING_INTEREST_MAILS_ENABLED` (systemd drop-in `opening-interest.conf`), `OPENING_INTEREST_SIGNUP: true` in `config.yaml` with one Go restart, the Apache rule (already deployed). One test signup with the maintainer's own address was confirmed by mail and then deleted. The form itself appears with `opening_interest_form: true` in `fundraising.json`. Revert: set the flag to false, remove `OPENING_INTEREST_SIGNUP` and restore `/etc/mielenosoitukset-api/environment` from the copy in `/root/opening-interest-activation-20261117T072858`, delete the drop-in; the database revert point is the nightly core archive `mielenosoitukset-core-20261117T024423Z.archive.gz`.

- **Suggestion IP addresses are removed after 90 days (2026-11-18).** The maintainer decided to keep storing the submitter's IP address and User-Agent on organisation and demonstration suggestions (Flask `save_suggestion` and `suggest_change`, and the Go handlers), but to remove them after 90 days. The daily job `purge_suggestion_ips` (`python -m mielenosoitukset_fi.scripts.purge_suggestion_ips --dry-run`) unsets `ip` and `user_agent` on `demo_suggestions`, `meta.ip` and `meta.user_agent` on `org_edit_suggestions`, and the same fields inside `cases.suggestion`, for suggestions created more than 90 days ago. It never deletes suggestions or cases. The scheduled job changes nothing until `SUGGESTION_IP_PURGE_ENABLED=1` is set in the Flask environment; `--dry-run` always works and only counts. The privacy notice does not list suggestion data, so it is unchanged. Moderator e-mails already sent keep the address; they are not touched.

- **Off-site backup copy and e-mail alerts (2026-11-17).** The maintainer decided
  (1) the off-site copy is an encrypted copy to their homelab, (2) the maintainer
  alone holds the encryption key, (3) backup failures alert by e-mail to the
  maintainer. Built as: `age` encryption on lc-main with a public recipient key
  only (the private key is never on the server or in the repository), rsync over
  SSH with a restricted write-only key to a landing directory, a receiving-side
  script that moves verified archives to a vault and applies the off-site
  retention (30 days core, 90 days full), a freshness check that alerts when the
  last off-site core copy is older than 36 hours (full: 9 days), and
  `backup-notify.py` replacing the log-only `OnFailure` line (site SMTP account,
  recipient from `/etc/mielenosoitukset/backup.env`). Hostnames, keys and the
  address live only on the servers. Losing the private key makes the off-site
  copies unreadable, so the maintainer keeps a second copy. Install and revert:
  [backups.md](backups.md). Not installed until the maintainer says go.

- **Dumps must never hurt the site; no ad-hoc daytime dumps (2026-11-17).** An
  ad-hoc core dump made lc-db's network stack saturate (ksoftirqd 100 %, 50 %
  packet loss) and the site answered 503. Maintainer: "ship a bit slower rather
  than the site going down". Rules: (1) dumps run only 03:00-05:00 Helsinki, from
  the timers (01:30 UTC), never by hand by day; (2) they are throttled (`pv`,
  default 1 MiB/s compressed), read one collection at a time, never overlap, and
  skip with an alert mail when lc-db ping is already high; (3) activations and
  migrations back up with the latest nightly archive plus a `mongoexport` of only
  the touched collections, not a new dump; (4) the weekly full dump becomes monthly
  if a watched run shows it cannot be made gentle. The rate is unmeasured until a
  watched run with the maintainer's go. Dumping on lc-db with `rsync --bwlimit` is
  the documented next step, not built. See [backups.md](backups.md).

## Go write APIs

- **Contact form `POST /contact` in Go, shipped dark (2026-11-17).** The maintainer approved exact Flask parity, shipped off, with activation per API only on their go. Go enqueues the support mail (Flask's worker sends it) and counts the same Flask-Limiter quotas (`limits.counters`); Flask stays the session owner and answers a read-only token check on `/api/session` (header `X-Contact-Form-Token`, behind `AUTH_BRIDGE_SCOPES`); Go consumes the token hash once. Flag `CONTACT_GO_ENABLED`, default off, no Apache change, no new schema. Known gap before activation: Go cannot write Flask flashes, so the React screen must show the `?contact=` outcome. Details, activation and revert: [go-contact.md](go-contact.md).

## Suggestion forms in Go

- **Suggestion writes move to Go, dark first (2026-11-17).** `POST /organization/<id>/save_suggestion` and `POST /suggest_change/<demo_id>` have Go handlers with exact Flask parity (stored fields, case record, queued moderator mail, validation, redirects), behind `SUGGESTIONS_GO_ENABLED` (default false, no Apache rule). Defaults chosen by the coordinator because the change is revertible: no new schema, index, session or auth change; the reporter's account id is read only through the existing read-only session call; Flask's worker keeps sending mail. Activation, the flash replacement and the case-number allocator are separate approvals. See [go-public-api.md](go-public-api.md).
- **Suggestion forms: answers to the open questions (2026-11-17, coordinator, revertible because the routes ship off).** (1) The missing flash message is replaced by a React notice driven by a query flag, in a separate small pull request before activation; it needs a visual reviewer SHIP. (2) An atomic case counter is a separate change, proposed at activation. (3) A failed mail insert is only logged, as in Flask. (4) Stricter per-client limits are decided at activation. (5) A malformed organisation id stays a 400. (6) Markdown edge cases outside the test corpus are accepted, because output is escaped and allowlisted.
- **Bio written by Go is limited to 5000 characters (2026-11-17).** Flask stores any bio; 5000 is the length the page already reads and the old textarea allowed. The Go route
  `POST /api/account/profile` (behind `ACCOUNT_SETTINGS_WRITES`) trims it, strips bidi override characters, refuses more than 5000 characters
  and control characters other than newline and tab, and stores an empty bio as `null`. The
  Flask path is unchanged. See [account-pages-react.md](account-pages-react.md).

## Account settings in Go

- **General settings written by Go, change mail queued by Go with Flask parity (2026-11-18, coordinator).** `POST /api/account/settings` (behind the account write flag, no new flag) changes display name, city, language and dark mode, copies a changed display name to `users.displayname`, and inserts the same "Käyttäjäasetusten muutokset" mail Flask would into `email_queue`; Flask's worker sends it, Go never does. Parity is pinned by a golden fixture from the real Flask render. The mail's field order is fixed (city, display_name, language, dark_mode) because Flask's is a set. Go is stricter on input (field list, 40/100 character limits, city list, `fi` only). Dark mode is a stored preference only. Activation needs the maintainer's go. See [account-pages-react.md](account-pages-react.md).
- **Backup alerts go to Bark push, e-mail is the fallback (2026-11-18).** The
  maintainer prefers a Bark push (iOS) over e-mail for ops alerts. `backup-notify.py`
  tries Bark first (`BARK_KEY`, `BARK_URL` default `https://api.day.app`, HTTPS only,
  10 s timeout), then e-mail if `ALERT_EMAIL` is set, and exits non-zero when no
  channel works so the failure is visible. The key lives only in the root-only
  `backup.env` on the server and is never logged. The push names only the label and
  the failed check. Setup: [backups.md](backups.md).
- **Suspended, banned and deactivated accounts have no public profile (2026-11-18, maintainer).** The public profile page and the Go profile read answer "not found" for an account with `security_suspension.active`, `banned: true` or `active: false`, the same as for a missing user, so a profile cannot show that an account is suspended. Deleted or anonymised accounts need no rule: the code has no such marker and a deleted account has no document. Unconfirmed accounts stay visible. Flask `profile.py` and `go-api/profile.go` apply the rule; revert by removing the check in both. See [account-pages-react.md](account-pages-react.md).
## Lockdown gate when the status read fails

- **A failed lockdown read no longer closes the site (2026-11-17, approved by the maintainer 18.11.2026, including staying open after a restart during a database outage).** The shared public gate (Go API, React host, Flask; collection `panic`) used to fail closed after 30 seconds without a successful read, so a slow database closed the whole site on 17.11.2026 at 09:31 and 09:34–09:43 Helsinki although no lockdown was set ([investigation](investigations/site-503-2026-11.md)). Rule in all three implementations: a successful read that says locked applies at once and is sticky (a failed read never reopens a locked site); after a successful "not locked" read a failed read keeps that answer for 15 minutes (`PUBLIC_GATE_STALE_SECONDS`) and then closes; a process with no successful answer yet (restart during an outage) stays open; the local emergency override closes the gate on every failed read, in any state (`PUBLIC_LOCKDOWN_OVERRIDE=closed` or the file `PUBLIC_LOCKDOWN_OVERRIDE_FILE`, default `/etc/mielenosoitukset/lockdown-override`). Read failures are logged (at most one line per 30 seconds, with a count since start). Trade-off: a database outage cannot be used to bypass a lockdown, because the lockdown lives in the same database, a locked answer is sticky, and a new lockdown cannot be written while the database is down; the cost is that during an outage a lockdown set from another process or just before a restart is applied only once a read succeeds, or through the override.

- **A slow lockdown status read no longer holds every request (2026-12-11, VELOCITY resilience).** The Go API and the React host now read the status in the background. Once the gate has had a successful answer, a request that finds the next read in flight waits at most 50 ms (`PUBLIC_GATE_WAIT_MS` on the React host) and then uses the last answer; the rules above are unchanged and are applied to that answer. With the local override present, such a request is closed instead, as it was when every request waited for the read and the read then failed. Before, every request, cached ones included, waited for the whole read (up to 1 s in Go, 1.2 s on the React host) once per second, so a slow database slowed every public page. Until the gate has had a successful answer (after a start, or a restart during an outage), every request still waits for the read in flight however long it takes, as before, so a process started during a lockdown never serves before it has asked. After that, a read still in flight after 2 s (Go) or 2.5 s (React host) has ignored its own timeout: it counts as a failed read under the rules above and a new read starts. Its late answer is dropped if it is "open" or a failure, because a newer read may already have answered; a late "locked" always applies, so a lockdown is never dropped. A panic in the read also counts as a failed read. Trade-off: a new lockdown takes effect up to about one read later than before (about 2 s across Go and the React host, on top of the one-second polling). Flask's gate still reads under its lock. Evidence: `docs/performance/velocity/experiments/20261211-load-lockdown-gate-slow-db.json`. Revert: revert the pull request.

## Decisions log merges as a union

- **Two branches that both add entries keep both (2026-11-19, maintainer request).** `.gitattributes` marks `docs/decisions.md` with `merge=union`, so a local `git merge origin/main` keeps both sides instead of stopping on a conflict. GitHub web and merge-queue merges ignore this setting, so a branch that conflicts there still needs `main` merged in locally first. Revert: delete the line from `.gitattributes`.

- **Token pages stop writing on GET (2026-11-20, maintainer).** `/kampanja/confirm/<token>`, `/auth/confirm_email/<token>` and `/orgs/accept_invite` confirm or join in the GET itself, so a mail scanner or prefetch can trigger them. Each becomes a React page with a confirm button plus a Go POST that does the write, one draft PR per page, all dark (own env flag, default off; Apache rules commented until the maintainer's go; Flask stays live). The campaign volunteer confirmation is first: `POST /api/campaign-volunteers/confirm`, flag `VOLUNTEER_CONFIRM_GO_ENABLED`, atomic consume, same outcomes and status codes as Flask. See [volunteer-confirm-react.md](volunteer-confirm-react.md). Revert: re-comment the Apache rules; Flask is untouched.

- **E-mail confirmation follows the same split, key question open (2026-11-20).** `GET /users/auth/confirm_email/<token>` becomes a React button page plus `POST /api/account/confirm-email` in Go (flag `EMAIL_CONFIRM_GO_ENABLED`, off). Go must verify Flask's HS256 token, which needs the signing key; the route takes it from `EMAIL_CONFIRM_JWT_KEY`. Whether that is Flask's `SECRET_KEY` (also the session key) or a derived key minted by a changed Flask issuer is for the maintainer and the security review to decide before activation. See [email-confirm-react.md](email-confirm-react.md). Revert: re-comment the Apache rules, unset the variables.

- **Organization invitations: read and accept in Go, dark (2026-11-20).** `GET /users/orgs/accept_invite` joins in the GET itself. It becomes a React page that reads `GET /api/organizations/<id>/invitation` and joins with `POST …/invitation/accept` (flag `ORG_INVITE_GO_ENABLED`, off, inside the auth bridge, same guards as the other signed-in Go writes, atomic claim of the invitation, `$setOnInsert` membership, audit row, system teams refused). Exact e-mail matching is kept. See [org-invite-react.md](org-invite-react.md). Revert: re-comment the Apache rules, unset the flag.
## Demo suggestions in cases and case notices

- **One page to decide a new demonstration (2026-11-21, Olivia).** The email link and the case are the same place: the link opens the case page, the same buttons and layout as in Tapaukset; extra actions appear only when the person has logged in with the rights. Everyone who may decide a demonstration, city admins and moderators on duty included, uses that page. Removed: the separate link page's decision form, the content-only review page (`/admin/demo/review/<id>` redirects to the case), `POST /admin/demo/accept_demo/<id>` and `POST /api/admin/demo/bulk_decide` (no UI or service called them). The link still gives no login: a case-only session marker lets the recipient act on that case's routes (`utils/case_links.py`). Map and reasoning: the demo-flow simplification guide. Wording is plain Finnish and non-technical readers are the target.

- **Demo suggestions become cases; new cases notify in the inbox only (2026-11-20, maintainer request, issue #1217).** Olivia asked that demonstration suggestions also show up in the admin cases, because on the separate suggestions page they were easily missed, and that cases send notifications. Notices go to the site inbox, and she then asked for e-mail too: admins with case rights everywhere (full admins and global case grants) always get the mail, other admins (city-scoped case rights) opt in on the case list (`users.case_notice_emails`), and each case records and shows which admins were notified and mailed ("for admins always but we should know which admin gets pinged"). Mails are queued one recipient each, only when the inbox notice is first created, so reruns never mail twice. The support mailbox keeps its existing suggestion mail. The background job `deliver_case_notices` (every 2 minutes) opens a `demo_edit_suggestion` case for each open `demo_suggestions` document, reusing the suggestion's `_id`, and closes it once the suggestion is applied, rejected or closed. A job rather than the write handlers covers the Flask and dark Go suggestion writers alike without touching their parity. The case copies no IP address, User-Agent or suggested values; review and apply stay on the suggestion page. Recipients are the active accounts for which `case_scope_query(user, "VIEW_CASE")` includes the case, so city admins only hear about their own cities; the inbox rechecks that and hides the notice when the case closes. Only cases created in the last two days are notified, so switching on does not flood inboxes with history, and city admin applications keep their own national-team notice. All parts are off until `DEMO_SUGGESTION_CASES_ENABLED`, `CASE_NOTIFICATIONS_ENABLED` and (for mail) `CASE_NOTIFICATION_EMAILS_ENABLED` are set in the Flask environment; unsetting them is the rollback.
- **Case suggestions, notices and mails switched on by default (2026-11-20, maintainer go).** Olivia approved switching all three on and asked for it through a pull request rather than server access. The three switches now default to on in code; setting one to `0`, `false`, `no` or `off` in the Flask environment turns that part off, and reverting the pull request restores the old off-by-default behaviour. Previews and tests stay safe: previews run with `ENABLE_EMAIL_WORKER: false` and a local mail catcher, and the tests set every switch explicitly.
- **Structured reasons for rejecting a demonstration and closing a case (2026-11-20, maintainer request).** Olivia asked for a better reject flow with duplicate as a reason. Both dialogs now offer a fixed list (handled (close only), duplicate, spam, out of scope, not enough information, other) plus a note, required only for other. A duplicate names the original: a demonstration picked by title search when rejecting, a case number when closing; the case history stores the key, label, note and the original's id and shows a link to it. A city admin can only point at a case they may view, and an unknown or hidden case gets the same "not found" answer. Requests with the old free-text `reason` are read as other with that note, so older clients keep working. Closing also fills `meta.closed_reason` (shown on the case), and reopening clears it.
- **Every rejection path takes a structured reason (2026-11-29, maintainer decision R02, kept).** Olivia chose to keep and build R02. The fixed list now applies on all Flask rejection paths: `POST /api/admin/demo/<id>/deny` (no reason, 400), the case page, Hallinto's decision on an escalated case (optional `reason_key` and `duplicate_of`; old callers sending only text count as "other"), the demonstration suggestion and the organisation suggestion (own shorter list: already done, not enough information, spam, out of scope, other). The reason is stored on the demonstration's `moderation_decision` (replaced by any later decision), appears in the submitter's rejection email (the fixed reason only; the moderator's note stays internal, except for "other" where the note is the reason), and the Hallinto rejection review reads it even when no case history exists. The email names the reason, never who decided. City admin applications and organisation requests are decided in Hallinto, which owns their reasons.
- **Campaign volunteer signup in Go, shipped dark (2026-11-20).** `POST /kampanja/api/volunteers` has a Go implementation with exact Flask parity (validation, role chips, hashed rate-limit documents in `volunteer_signup_attempts`, hashed link token, retention fields, welcome mail queued for Flask's worker). Flag `CAMPAIGN_VOLUNTEERS_GO_ENABLED`, default off, needs the auth bridge (private-campaign preview); no Apache rule is active and no schema changes. `GET /kampanja/confirm/<token>` stays with the token pages work; the Go side offers `confirmCampaignVolunteer` as an atomic, hash-or-legacy-token confirm. Activation and revert: [go-campaign-volunteers.md](go-campaign-volunteers.md); needs the maintainer's go and an independent security SHIP.

## Deleting an account

- **Delete what exists only for the account, keep abuse evidence pseudonymised, seal the identity offline (2026-11-20, maintainer, issue #596).** Olivia chose to keep what is needed to investigate abuse, to keep every record of an account with extra permissions (role other than `user`, `global_admin` or any global permission), and to make what is kept not directly linkable to the person. When an admin deletes an account, `admin/user_erasure.py` deletes its sign-in means and settings, deletes its other personal records unless it is privileged, and pseudonymises the rest: the account id becomes a stable fake id, the email, username and display name become a `poistettu-…` alias; IP addresses stay for abuse work. The real identity is stored only sealed with a public key (`ERASURE_SEAL_PUBLIC_KEY`); the private key is kept offline. Nobody can unseal in the app (Olivia, 20.11.2026, option "offline key only"); the unseal procedure will live in the separate administration system she is building. After `ERASURE_RETENTION_DAYS` (default 730, two years) the seal and the kept non-audit records are deleted; audit records stay pseudonymised. Procedure: [account-erasure.md](account-erasure.md). The privacy text needs a lawyer check.
## Audit trail for every write

- **Every database write is audited at the driver (2026-11-20, maintainer request).** Olivia: "every edit etc etc no matter how it's done should leave a trace so no untraceable edits can happen". Instead of a log call at each of ~480 write sites, every MongoDB client (Flask `DatabaseManager`, scripts, migrations, the Go API) carries an audit listener that writes one `audit_events` document per write: actor (ids only, no email, name or IP), path, filter, diff or inserted document with secrets redacted, outcome. Telemetry counters and the job leader lock are skipped, with reasons in [audit-trail.md](audit-trail.md). Retention 730 days by TTL (`AUDIT_RETENTION_DAYS`), matching account erasure. `tests/test_audit_trail_coverage.py` fails when code opens a client without the listener. Writes from outside the code base (mongosh, restores) are not covered yet. Revert: revert the pull request; `AUDIT_TRAIL_DISABLED=1` switches it off per process.
- **Old admin request log rows lose their stored credentials (2026-11-20, maintainer go).** Before the logger fix in #1247, admin request log rows stored the raw request (session cookie, Authorization header) and the admin's password hash. A one-time background job (`scrub_admin_log_secrets`) unsets `request.environ`, `request.headers` and `user.password_hash` on rows from before 20.11.2026 08:00 UTC. It keeps the rows and copies the User-Agent to `request.user_agent` first. The result (counts before and after) is written to `maintenance_markers` and shown as an `admin_log_secret_scrub` entry in the admin log. No separate backup copy is made, since it would only duplicate the credentials. The weekly full archive keeps the original rows until it expires (35 days locally, 90 days off site). Switch off: `ADMIN_LOG_SCRUB_DISABLED=1`.

## Hallinto city-admin appointment (C02)

- **`city_admin_v1` is exactly nine permissions for one city (2026-11-20, maintainer decision A3).** `LIST_DEMOS`, `VIEW_DEMO`, `EDIT_DEMO`, `ACCEPT_DEMO`, `CREATE_DEMO`, `GENERATE_EDIT_LINK`, `LIST_CASES`, `VIEW_CASE`, `EDIT_CASE`. The city is enabled only when the Hallinto decision allows it; otherwise an inactive city is rejected. Hallinto confirms an appointment only when the owner receipt reports exactly these, sorted. The writer lives in `mielenosoitukset_fi/admin/city_grants.py` and is shared with the existing user admin. It has no route yet: the internal route waits for Hallinto's action-bound fresh proof (I02) and stays disabled by default. Revert: revert the pull request; the legacy views keep working because they call the same writer.
- **Appointed city grants end on time (2026-11-21, Hallinto B3).** An appointment carries `valid_until`, the exclusive end instant; Flask stores it as `expires_at` and every permission read ignores the grant from then on, without a cron job. Grants without `expires_at` (all legacy grants) never expire.
- **Fresh MFA before an appointment takes effect (2026-11-21, Olivia).** The verifier approves in Hallinto and is redirected to Flask only for the step-up: a passkey or password plus TOTP; password alone does not count. One step-up lasts 15 minutes, and each approval still gets its own single-use proof bound to the exact grant. A verifier without either factor is asked to add a passkey first. The route stays off unless configured; Apache mTLS activation needs a separate go-ahead.
- **Organization and demonstration change history from the audit trail (2026-11-20, maintainer request).** Olivia: "Myöskin organisaatioilla pitäis olla muokkaus ja luontihistoriat". Organizations get an admin Muutoshistoria page and the demonstration edit history page shows every recorded change, both read from `audit_events` ([audit-trail.md](audit-trail.md#reading-the-history)). Access follows the existing edit rights. History starts when the trail was deployed.

## Public page look

- **One plain page heading for public pages; /ohjeet stays as it is (2026-11-20, maintainer).** An audit of every public React page found four different hero styles (navy gradient card, centred gradient card with an icon tile, gradient with glow on /ohjeet, pale card with a coloured stripe), which made the site look template-made. Olivia chose "fix the bugs and unify the look": the shared `.public-page-header` and the organisation page heading become a plain left-aligned title with a muted lead and a divider, like the cities, listing and status pages, and event cards are to be left-aligned with one login prompt per page. She asked to keep /ohjeet as it is for now. Admin pages are not affected. Revert: restore the gradient rules in `user-workspace.css` and `organization.css`.
## Site-wide cap on signup forms that send mail

- **Signups that mail a typed address get a site-wide cap (2026-11-20, maintainer go via the coordinator).** Campaign volunteer signup, fundraising reminders, the Pride banner list and campaign opening interest had per-IP and per-address limits only. After INC-2026-0001 the contact form got a global limit because many sources together get past per-IP limits; these forms now get the same: per form, 30 signups per 10 minutes and 200 per day (`go-api/signup_mail_cap.go`). Over the cap the form answers like the per-IP limit (429, "try again later"). The first refusal in a window writes one `signup_mail_cap_reached` entry to the admin log, so the team sees it without a mail per request. The counters are Go rate rows in `demo_submission_tokens`, removed by the existing cleanup after 48 hours. Change the numbers in `signupMailCaps`; revert the pull request to remove the cap.

## Token confirm pages switched on

- **Volunteer and e-mail confirmation pages switched on (2026-11-21, maintainer go relayed by the coordinator).** After #1322 was live and green, `VOLUNTEER_CONFIRM_GO_ENABLED`, `EMAIL_CONFIRM_GO_ENABLED` and the derived `EMAIL_CONFIRM_JWT_KEY` are written by `deploy/go-api/configure_environment.py` on every deploy (on by default with public submissions, `VOLUNTEER_CONFIRM_GO: false` / `EMAIL_CONFIRM_GO: false` opt out), and their Apache rules are active. `release_routing.sh` installs the include only after both Go routes answer GET with 405. The deploy derives the key itself because the Go environment file is rewritten on every deploy, which would drop a hand-written key. Organization invitations follow in a separate change, since they also need `BOARD_ORG_ID`. Revert: re-comment the Apache rules and deploy.

- **Organization invitation page switched on (2026-11-21, maintainer go in the thread).** Olivia confirmed `BOARD_ORG_ID` is set in production `config.yaml`. `configure_environment.py` now writes `ORG_INVITE_GO_ENABLED` with the auth bridge on (default on, `ORG_INVITE_GO: false` opts out) plus both team ids, and only when both ids are valid; the Apache rules are active and `release_routing.sh` checks the Go accept route answers GET with 405 first. Revert: re-comment the Apache rules and deploy.

## National moderators on duty shifts

- **Moderation rights only during a duty shift, checked on every request (2026-11-21, maintainer).** Per the hallintomalli OT appoints national moderators; Olivia's handoff requires that their rights are active only during a shift, enforced on the server and not dependent on a scheduled job. Olivia chose the right set on 21.11.2026: `LIST_DEMOS`, `VIEW_DEMO`, `EDIT_DEMO`, `ACCEPT_DEMO`, `LIST_CASES`, `VIEW_CASE`, `EDIT_CASE` and `GENERATE_EDIT_LINK`, nationwide (no deletion, no user, organization or city management), and a 30-minute grace after a shift ends so started work can be finished. Appointments live in `national_moderators`, shifts in `moderator_shifts` (`utils/duty_shifts.py`). The login loader adds the shift's rights to the signed-in account for that request only; they are never saved, cannot be passed on through the user editor, and API, MCP and Hallinto lookups never see them. The moderator books their own shifts within the appointment and an OT member approves them; only an approved shift gives rights, and an appointment may allow booking without approval (`self_booking`) (Olivia, 21.11.2026). A moderator can never approve their own shift. Booking, approval and the list of all shifts with their states are on the admin page Vuorot (`/admin/vuorot/`), not in Hallinto (Olivia, 21.11.2026), so moderators need no Hallinto account; the appointment lists the accounts that may approve its shifts (`approvers`, OT members sent by Hallinto). A moderator with an unrevoked appointment can open the admin to book shifts, but gets no right off shift. Cancelling a shift, freezing or revoking the appointment ends the rights on the next request with no grace. Every write on shift carries `duty_shift_id` in the audit trail, and every state-changing request is logged in `moderator_duty_uses`. Writes come only from the Hallinto route, which follows the city-admin contract and is a separate change. Revert: revert the pull request; existing data then grants nothing.

- **One admin page for volunteer and sign-up lists (2026-11-21, maintainer: "control all volunteer stuff in the same way").** Campaign volunteers, Pride banner carriers and opening-event (avajaiset) sign-ups are shown on `/admin/kampanja/ilmoittautumiset`, one tab each, through `utils/volunteer_registry.py`. The collections and public forms stay separate (different data and retention). Admins can list, export CSV (formula-safe) and delete with a required reason; each export and delete writes a `volunteer_admin_actions` row (who, when, why, no personal data). Admins no longer confirm or edit sign-ups: only the person confirms, from the e-mail link. Applications and requests (city admin, organization) stay in cases. A new sign-up list is added by one entry in the registry.
- **Ending an appointment (2026-11-21, Hallinto B3c).** Revoke and freeze both remove city-admin access at once through `POST /internal/hallinto/v1/city-appointment-ends`. It has its own attestation context and proof action, is idempotent and reports what the account still has; Hallinto confirms its end only when no city, permission or role is left. A freeze is lifted only by a new appointment decision.
- **Ending an appointment (2026-11-21, Hallinto B3c).** Revoke and freeze both remove city-admin access at once through `POST /internal/hallinto/v1/city-appointment-ends`. It has its own attestation context and proof action, is idempotent, ends only the appointment's own grant and reports everything the account still has. A freeze blocks legacy grants until a new appointment decision lifts it.

- **Flask carries out Hallinto orders (2026-11-21, H12, H17).** `POST /internal/hallinto/v1/orders` sets the board team to the roster Hallinto sends (never empty, never Olivia removed, at most half removed per order) and removes a Flask role permanently. It has its own attestation context and proof action, and Flask never changes the board team by itself.


- **Role bundles written by Flask (2026-11-21, Hallinto role bundles).** `POST /internal/hallinto/v1/role-bundles` gives one account exactly one of `translator_v1`, `api_access_v1` or `admin_v1` (a role and an exact permission list that Flask owns), replacing any earlier bundle, with an exact-set receipt. A bundle expires on read at `valid_until`, and `.../{appointment_id}/end` revokes or freezes it at once. It has its own attestation contexts and proof actions, refuses elevated accounts and self-grants, and emails the account and the national admin team. The `ADMIN_RIGHTS_IN_HALLINTO` lock can go live once this route is.

- **Outbound organization invitations (2026-11-21, Hallinto O6).** `POST /internal/hallinto/v1/org-invitations` sends one plain mail to an organization's public address after a Hallinto decision and a verifier's fresh step-up. Off by default (`ORG_OUTREACH_ENABLED`). Addresses are kept only as hashes; a permanent opt-out list is checked on every send; accounts and role mailboxes are never invited (and a send never says whether an account exists: that case and a recent invitation both answer `not_sent`); limits are one per address per 90 days, one per organization per 30 days, 20 a day site-wide and 3 a day per verifier. The opt-out link shows a confirm page, so mail scanners cannot opt anyone out. Olivia reviews the public pages before the flag is turned on.

- **Organization access recovery carried out by Flask (2026-11-21, Hallinto O5).** `POST /internal/hallinto/v1/org-recoveries` turns a Hallinto decision into one single-use invitation (14 days, existing invitation machinery, role behind the `role_granted_by` marker) to an existing, plain, active account; it never grants access directly and never touches the national or board teams. For an owner change or lost access the earlier owners become `admin` only when the new owner accepts; nobody is removed, and if nobody accepts nothing changes. Off by default (`ORG_RECOVERY_ENABLED`). Every refusal is the same 422, so a refused call never reveals whether an account exists. Addresses are kept only as hashes; an opted-out address is not invited unless the person asked for the recovery themselves (`lost_access`).

- **Hätäsulku decided in Hallinto, kept in Flask (2026-11-21, Olivia).** The panic button is the site lockdown ("Hätäsulku", earlier "Panic Mode"), with its own plain-Finnish explanation (what it does, who decides, what still works, how to undo). Closing and reopening still need two different board members or one god with a login under five minutes old. The decision is normally made and recorded in Hallinto (Johtoryhmä), which sends a `site_lockdown` order (`close` or `reopen`) through the existing orders route, behind `HALLINTO_LOCKDOWN_ORDERS_ENABLED` (default off). The Flask page `/admin/governance/security` stays as the technical fallback and works with Hallinto down: an order writes the same security case and lock, so that page can always reopen. The dashboard card, statistics and the outreach pause now read the same lock names as the public gate (`global` and `security`); the card used to read only `global` and could show "off" for a closed site.

- **Admin account review twice a year (2026-11-22, Olivia).** Every account with admin rights (role, global-admin flag, any global permission, city/area grant, moderator appointment, national or board team) is stamped with `access_review` by `scripts/access_review.py stamp --apply` and must be confirmed by a Hallinto decision (order `access_review`, roster of accounts, same chain as the board roster). Rounds end 1.1. and 1.7. at Helsinki midnight, first 1.1.2027. Confirming moves the account's deadline one round on and is accepted only in the 45 days before a deadline (or when never confirmed). A stamped account past its deadline is a plain user on every read (like an expired role bundle); nothing is deleted and a later confirmation restores the rights. Nothing applies until `ACCESS_REVIEW_ENFORCE` is on. Olivia's account and `ACCESS_REVIEW_PROTECTED` ids never lapse, so the site cannot be locked out. Reminders at 30, 14, 7, 3 and 1 days via `scripts/access_review.py remind --send` (daily). Rights granted after the stamp to a stamped account still follow its deadline; re-run `stamp` to include newly elevated accounts.
- **Asking the holder and showing use (2026-11-22, Olivia via Hallinto).** The review list carries `evidence` (last login, last admin action, audit entries and demos in the last six months, cities) and `contact` (null or who mailed when, the reply `keep`/`drop`/`none`, a note). `POST /hallinto-oidc/access-reviews/contact` has actions `preview` (text, no address), `send` and `reply` (recorded by hand). A reply carries a structured `situation` (needs, keep_idle, partial with `roles`, give_up, inactive with `until`, no_answer, unreachable) plus a note; `reply` keep/drop/none follows from it and stays accepted on its own. `send` answers 409 `disabled` unless `ACCESS_REVIEW_CONTACT_ENABLED` is on; it is off by default and stays off in production until Olivia approves. One mail per account and round (fixed queue id); a contact belongs to its round and does not carry over.
- **Holders answer by link (2026-11-22, Olivia).** The contact mail was sent from the no-reply sender, so replies went nowhere. It now carries `Reply-To: hallinto@mielenosoitukset.fi` (config `ACCESS_REVIEW_REPLY_TO`; not tuki@, which feeds the shared cases box) and a signed link `/ylla-vastaus/<token>` (itsdangerous, salt `access-review-reply-v1`, bound to one account and one round, no sign-in). Opening the page records nothing; the form POST records the same structured answer Hallinto reads (`via: "link"`). The link can only record an answer, never grant rights. `POST .../access-reviews/contact` action `followup` sends one more mail with the link to someone already mailed and not yet answered (once per round). Link base is `ACCESS_REVIEW_REPLY_BASE`, default https://mielenosoitukset.fi.
- **Superadmin and god route for Hallinto decisions (2026-11-22, Olivia: "no doubling").** `POST /internal/hallinto/v1/elevated-appointments` carries out `superadmin_v1` and `god_v1` decisions (`elevated_grants.apply_elevated_v1`), with its own proof action (`elevated_v1`) and attestation context (`hallinto-elevated-v1-attestation`), the same step-up page as other appointments, a state read at `/elevated-grants/<account>` and receipts through `/operations/by-key`. It is off unless `HALLINTO_ELEVATED_ENABLED` is exactly `true`; routes then answer 404. This is the replacement that must be live before the board-vote page `/admin/governance/clearances` is removed (H8). Flask keeps god enrollment, fresh login and emergency revocation.

- **Video guides: public ones on /ohjeet, role ones behind a personal link (2026-11-22, Olivia).** Guides for people who are not volunteers yet (account, reporting, applications) are public on `/ohjeet`, so someone who cannot sign in can still watch them. Guides for roles are on `/ohjeet/k/<token>`: the personal link works as a password that needs no typing. The token is random, only its hash is stored (`guide_links`), one live link per person, never indexed (`X-Robots-Tag`, no referrer, no cache) and dead as soon as the account has no role with a guide (checked on every use). Mailed with the role bundle confirmation (to the account holder only) and resendable from the admin sidebar's Ohjeet page; a user editor can send it to someone else. Videos stay on cdn2, captions in `static/guides`. All videos use practice data only.
- **Flask's Hallinto tab removed (2026-11-22, Olivia: "no doubling", H14).** The sidebar item opens Hallinto (`HALLINTO_URL`); `/admin/governance/` redirects there (or to the admin dashboard without it); the tab strip is gone. Kept as unlinked technical pages: `/admin/governance/security` (suspend, lockdown), `/admin/governance/clearances` (still hosts the USB god-emergency step the emergency panel links to, and the legacy board vote until H8 removes it once the Hallinto superadmin route is verified in production), `/admin/governance/audit` (read-only archive) and `/admin/cities/` (publication switch). God login now lands on `/admin/`.

- **Old organization admin-log events are copied into the change history (2026-11-22, maintainer go).** The organization history page reads `audit_events`, which starts 20.11.2026. A one-time background job (`backfill_org_history`) copies older organization events from `admin_logs` (create, edit, verified change, delete, suggestion applied, role/invite/membership changes) into `audit_events` as rows marked `legacy: true`: original time, admin user id, action label, `verified` before/after and the names of suggestion fields. No email, name, IP or request data, and no guessed values. Rows have the id `legacy-admin-log:<admin_logs id>`, so repeating the job writes nothing twice; only events older than the live trail are copied. The result (counts per event, rows without a usable organization id) is stored in `maintenance_markers` and shown as an `org_history_backfill` entry in the admin log; one `legacy_backfill` row in `audit_events` records that it ran. Organization edits made outside the admin organization pages (organizers' own edit pages, the Go API, scripts) were never in `admin_logs`, so they stay unknown before 20.11.2026. Switch off: `ORG_HISTORY_BACKFILL_DISABLED=1`.

- **Old organization edits show which fields were sent (2026-11-22).** Old `admin_logs` browser request rows keep the *names* of posted form fields (`request.form_keys`) but never values. The backfill job has a second step (marker `org_history_backfill_2026_11_fields`) that adds those names, limited to the organization form fields (name, description, email, website, logo_url, verified, social media), to the matching backfilled edit row (same organization and admin within 15 seconds) or creates one row. Edits logged twice by two request hooks collapse into one. Values before 20.11.2026 cannot be recovered from the logs; only archive comparison could show them.

- **Hallinto sign-in and the campaign stay open during a lockdown (2026-11-22, Olivia).** Flask serves `/hallinto-oidc/`, `/internal/hallinto/`, `/kampanja/` and `/keräys` while the public gate is closed, the React host serves `/kampanja/` and its confirmation links, and the Go API keeps `/api/campaign/publication` and `/api/fundraising/details`. So a lockdown decided in Hallinto can also be lifted there, and the maintenance page can link to the campaign. Rate limits still apply.
- **org_admin is an account role that follows organisation membership (2026-11-22, maintainer decision).** Owner or admin of an organisation gets `users.role = "org_admin"` (if the account has no other site role) and an `admin_scope_grants` row for that organisation, automatically, on every membership write and every 5 minutes by `sync_org_admins` (covers the Go API). Losing the membership role ends the grant. Hallinto only reads and can end a grant (revoke/freeze, blocks re-grant while the account stays admin). Membership-role rights are phased out by 1.1.2027 (1.3.2027 at the latest). Org admins read and note the cases of their own organisation and its demos (no other people's contact details); deciding `new_demo` needs the organisation's approval right, which Hallinto grants. See [org-admin-role.md](org-admin-role.md). Switch off: `ORG_ADMIN_ROLE_ENABLED: false`.
- **Organisation approval right (2026-11-22, maintainer decision).** A verified organisation can hold the right to approve its own demonstrations; Hallinto grants, refuses and ends it (organisation request case, feed, own proofs and attestations), Flask checks it at decision time. It gives no permission and no role to any account: the organisation's owners and admins (`org_admin`) may decide the `new_demo` case when every organiser of the demonstration holds a live right, otherwise moderators decide. Losing `verified` ends it at once; the owner may give it up; frozen organisations cannot ask again. Off: `ORG_APPROVAL_RIGHT_ENABLED` (turned on only by PR and deploy). See [org-admin-role.md](org-admin-role.md).

- **CI runs on our own runners by default, in parallel (2026-11-22, Olivia).** Flask tests for pushes and same-repository PRs run on the AX41 runners (isolated KVM VMs, internet only); fork PRs stay on GitHub-hosted runners. The suite runs as four size-balanced shards (`scripts/ci_test_shard.py`), each with two pytest-xdist workers; `python-tests` is the gate job that needs every shard. Test databases are per worker, Redis uses one database per worker, and a worker no longer drops other workers' test databases. The runners are KVM VMs with their own kernel, so the standard `mongo:8` image runs there. Move back with the variable `MOSO_CI_RUNS_ON` set to `"ubuntu-22.04"`.

- **Share CI MongoDB inside the 16 GiB AX41 budget (2026-11-22, Olivia).** Three 4 GiB runner VMs run three Flask shards and share a 4 GiB MongoDB VM on the CI bridge. MongoDB requires TLS and grants the CI account access to explicitly named Python and Go databases. One job owns each runner's databases at a time. The job resets them before testing and at exit. A nightly cleanup uses the same slot leases to drop databases left behind for 24 hours. Hosted jobs and runners without the shared URI keep their disposable database.

- **Authorize Flask CI by workflow revision.** The public Flask workflow calls a reusable shard workflow pinned to a commit on the AX41 runner-group allowlist. Only a same-repository pull request or a branch dispatch uses AX41. Fork PRs and merge queue jobs use standard GitHub-hosted runners, and the hosted `python-tests` job preserves the required check name. To update the reusable workflow, publish and allowlist its new revision before changing the caller, then retire the old revision after verification.

- **Browser tests stay out of the required check (2026-11-23, Olivia).** Chromium tests (any test using `browser_page`/`playwright_browser` or marked `e2e`) are deselected on GitHub Actions unless `MOSO_BROWSER_TESTS` is set, so slow runners cannot block merges. The `Browser tests` workflow runs only them on every push to `main`, nightly at 02:17 UTC, and on dispatch, on GitHub-hosted runners. Local runs are unchanged.

- **Valitukset are stored here, decided in Hallinto, and answered without naming a decider (2026-11-24, Olivia).** `appeals` holds a valitus or oikaisuvaatimus with the complainant's name and address. Hallinto reads them without the address (`/hallinto-oidc/appeals/list`), a member can type one in from a mail to hallinto@ (`/appeals/create`, which queues one confirmation), and its step (`/appeals/update`) links its case or sends the päätös. The päätös is a closed set of fields (`utils/appeals.py`, `LETTER_FIELDS`): deciding body, päätösnumero and valitusnumero, date, subject, outcome, reasoning and whether it is final. Anything else Hallinto sends is dropped, so no name of a member, verifier or voter is ever stored beside it or mailed. The päätös mail is queued under a fixed id (`appeal-decision:<id>`), so it is sent at most once, with `Reply-To: hallinto@mielenosoitukset.fi`. A decided appeal takes no other päätös. The public form and status page are a later slice. The public terms (section Valitusprosessi) still say the päätös is final and must be changed, with the privacy notice, before the process goes live: see `docs/appeals.md` in the Hallinto repository, "What needs a lawyer".

- **Retention for personal data in logs (2026-11-24, Olivia).** Login logs and `malicious_reports` are deleted after 12 months (login rows of a user with an open security case stay until it closes). `demo_submission_errors` lose their form snapshot after 30 days and are deleted after 90. `demo_reminders` lose IP and User-Agent after 90 days; the address stays until unsubscribe. The daily job `purge_personal_logs` (`python -m mielenosoitukset_fi.scripts.purge_personal_logs --dry-run`) does nothing until `PERSONAL_LOG_RETENTION_ENABLED=1` is set; `--dry-run` only counts. Switching it on is a separate PR and deploy. The privacy notice must list these periods before the flag is turned on. Not done yet: password-reset visit logs and error reports (no matching collection found), the 24-month inactivity cap for reminder addresses, and the inactive-account job (#1174, separate PR).

- **Appeal retention (2026-11-24, Olivia via coordinator).** The complainant's name, address, own text, subject title and status link are deleted 3 years after the päätös (`APPEAL_RETENTION_DAYS`, default 1095; 0 disables), by the daily job `purge_appeals`. Why 3 years: the general limitation period for claims. The päätös, its number and the case record stay: they hold no complainant data. Open appeals are never purged. The 3 years is also a question for the lawyer (see the terms and privacy draft PR). The two mail queue rows of the appeal (confirmation and päätös, which hold the address and text) are deleted with it.

- **Inactive accounts and the rest of the log retention (2026-11-26, Olivia's 24 Nov policy, #1174).** Daily job `purge_inactive_accounts` (`python -m mielenosoitukset_fi.scripts.purge_inactive_accounts --dry-run`; rules in `utils/inactive_accounts.py`). An ordinary account with no login for 24 months (never-logged-in accounts count from creation) gets a first warning mail, a final warning 23 days later and is deleted with `hard_delete` after 30 days from the first warning, at least a day after the final warning. A login after the first warning cancels it. Never touched: accounts with a role other than `user`, `global_admin` or `global_permissions` (includes org_admins), organization owners and admins (so no sole owner is orphaned), accounts with an open case (a case they submitted that is not closed, or an open security case) and accounts without an email or already closed for deletion review. It does nothing until `INACTIVE_ACCOUNT_DELETION_ENABLED` is set; `--dry-run` counts and sends nothing. `purge_personal_logs` also deletes `reports` (public error reports) after 12 months, visit rows of password-reset links (`password_changes` with `visit` true and not `changed`) after 30 days and reminder subscriptions 24 months after creation. Switching either flag on is a separate deploy, dry run first. The privacy notice lists all of it.
- **Admin Bark push for new cases (2026-11-29, maintainer request, TODO "Admin notifications and Bark").** New cases already reach admins in the inbox and by e-mail (and SMS in #1484); Bark adds a phone push for admins who opt in by saving their own device key on the case list. Urgent case types send time-sensitive. The push carries only case number, type and link, because it passes through a push service. Off until `BARK_CASE_ALERTS_ENABLED` is set; unsetting it is the rollback. One attempt per new notice, capped at 20 per admin per hour. See `docs/admin-notifications.md`.

- **Questions to demonstration submitters (2026-11-29, issue #976, CASE-01/02, Olivia asked to do all roadmap work).** Handlers with `EDIT_CASE` on a case (city admins inside their city) write to the reporter of any case from the case page (widened the same day at Olivia's request from new-demonstration questions to every case type that has a contact address: new demos, error reports, suggestions, cancellation requests, organisation and account requests; support tickets keep their own mail reply; contact comes from the case, the new-demo submitter record, the suggestion reporter or the opening account's e-mail; the reporter's page shows only open/closed state, plus the demonstration decision for a new demo) (`POST /admin/case/<id>/ask_submitter/`). The question is queued as an acknowledged mail (new kind of mail to real people, so the whole feature is off until `CASE_QUESTIONS_ENABLED` is set) and stored in `case_questions` (author, recipient, full text, time, queue id; replies are `direction: in`). The mail carries a private link `/vastaa/<token>`: a purpose-bound credential in `case_answer_links` (`secrets.token_urlsafe(32)`, only the SHA-256 hash stored, valid 30 days, one active link per case, a new question rotates it, a handler can revoke it, a mail that cannot be queued revokes it). It is not a `magic_links` demo token, so it can never edit, approve or cancel anything. The page is React; reads and writes are same-origin JSON POSTs to Flask (`/api/case-answer/status|reply`, token in the body, never in a URL query; no-store, noindex, no-referrer; replies limited to 10/min and 60/h; Matomo not loaded). Unknown, malformed or other-purpose tokens answer the same `invalid`; revoked and expired answer 410. It shows only the demonstration title/date/city, a plain status (awaiting answer, in review, approved, rejected, cancelled, closed) and the messages, never notes, audit data, handler names, e-mail addresses or admin links. Answers are plain text up to 2000 characters, rendered as text, stored once per `request_id` or identical text within 5 minutes. Awaiting information is `cases.meta.info_state` (`awaiting`/`answered`) only: the city review deadline is not reset or extended, and the mail says so. An answer gives each current handler (`case_recipients`, the new-case scope) an unread inbox notice `case_answer`, and mail under the same `wants_email` rule, with no answer text in the mail. Open for Olivia before switching on: consent and retention wording for the stored correspondence (proposal: follows the case, deleted with it), what a forwarded link exposes (the thread of this one case, nothing else), and recovery (a handler asks again, which issues a new link). A Go port of the two public calls is a follow-up; until then the page reads and writes through Flask. Revert: unset the flag; the Apache rule only serves a page that then answers "link not recognised".

- **SMS through our own Android phones (2026-11-29, Olivia).** Texts go through old Android phones running the open-source SMS Gateway app in local-server mode, reached over the tailnet. Uses: admin notices about waiting cases (opt-in) and a login code fallback. Built behind `SMS_GATEWAY_ENABLED`, off by default. Numbers come only from verified accounts (never from a public form), Finnish mobiles only, daily caps per user and globally. SMS login codes cost money, so no account gets them by itself: only a Hallinto decision (`users.sms_login_exception`, with reason and expiry) allows them, for admins and ordinary users alike; `god` never. Hallinto step-up stays passkey or password plus TOTP. See [sms-login-exception-contract.md](sms-login-exception-contract.md). See [sms-gateway.md](sms-gateway.md).

- **SMS login exceptions granted from Hallinto (2026-11-29, Olivia).** OT (Operatiivinen toimintakunta) decides, case by case and for a special reason, who may get login codes by SMS, because texts cost money. Flask carries out the decision: `POST /internal/hallinto/v1/sms-login-exceptions` (grant, at most 90 days, no self-grant, never `god`), `.../{grant_id}/end` (revoke or freeze) and a read with this month's SMS count per account, all behind `SMS_LOGIN_EXCEPTION_HALLINTO_ENABLED` (off; turned on only by PR and deploy). Own proof actions and attestation contexts; every write is audited and journaled. See [sms-login-exception-contract.md](sms-login-exception-contract.md).
- **Security logs kept, pseudonymised (2026-11-29, maintainer).** `login_logs` and `malicious_reports` are not deleted after 12 months. `purge_personal_logs` instead cuts the IP to /24 (IPv4) or /48 (IPv6), removes the User-Agent (and reporter email for malicious reports) and sets `anonymized_at`; rows of a user in an open security case are left alone. Other rules (error reports, submission errors, reminders, reset visits) are unchanged. Notice text in `PrivacyContent.tsx` and `_privacy_fallback.html` updated together. Flag still off.
- **Linkable pseudonyms for old security records (2026-11-29, maintainer).** Deleting old rows would break investigations (e.g. an IP that spams repeatedly). `login_logs`, `malicious_reports` and `reports` are therefore kept; after 12 months `purge_personal_logs` cuts the IP to /24 or /48, adds `ip_token`, replaces emails with `<field>_token` and removes the User-Agent. Tokens are HMAC-SHA256 with a key outside the database (`PSEUDONYM_PEPPER`, or the file `PSEUDONYM_PEPPER_FILE`, default `/etc/mielenosoitukset/pseudonym-pepper`, 32+ characters), stable across collections (`utils/pseudonym.py`). Without the key the job leaves these rows alone. Re-identification means guessing candidates and hashing them with the key; only `/admin/pseudonym-lookup` (global admins, POST, audit-logged with the token, never the raw value) does that. Agents never create the key; the maintainer sets it. Not yet pseudonymised: closed-case submitter data, submission errors, reminders and reset-link visits keep their earlier rules. Notice text updated in both places.
- **Objection notice for suggested organizations (2026-11-29, Hallinto O3).** A suggested organization gets one plain mail (no applicant, no handler named, replies to hallinto@) and seven days to object before Hallinto may approve the suggestion. Sending is off (`ORG_NOTICE_ENABLED`, default false) until Olivia says yes, because it is a new kind of mail to real organization addresses. A handler records an objection by hand; own requests keep the channel proof and need no notice.
- **Personal log retention switched on (2026-11-29, maintainer go).** `purge_personal_logs` runs by default; `PERSONAL_LOG_RETENTION_ENABLED=0` switches it off. Backups: daily and weekly Mongo dumps with off-site copy. The pseudonymise rules do nothing until the key exists (see the linkable-pseudonyms entry); the other rules (submission errors, reminder IP/UA and 24-month cap, reset-link visits) act as listed in the privacy notice.
- **Retention job never deletes (2026-11-29, maintainer).** After the flag-on (#1493) the maintainer chose "no deletion, linkable pseudonyms". `purge_personal_logs` now has no delete rule: submission errors lose `form_snapshot` at 30 days, then their IP is pseudonymised at 90 days; reminders pseudonymise `user_ip` and drop `user_agent` at 90 days; reset-link visits pseudonymise `ip`/`email` and drop `user_agent`/`token_hash` at 30 days. The 24-month reminder subscription cap is off until it can be done without breaking the mailer (open). All pseudonymising needs the key. Notice text updated in both places.
- **Follow tags and cities by e-mail (2026-11-29, maintainer go: "build both", #117, #121).** A fourth list on the signup system: double opt-in, one-click removal, collection `follow_subscriptions`, Go routes `/api/follow*`, Flask jobs for mail. One digest per address per period, never one mail per demonstration: weekly on Monday from 09:00 Helsinki (default) or instant batches (6 hours apart, three a day, silent baseline first). Only validated site values (catalog cities, tags real events carry) appear in mails to a typed address; new follows on a confirmed address need their own confirmation. No IP or user agent is stored, so nothing needs pseudonymising; email stays until unsubscribe, with a 24-month cap after the last confirmation; the row keeps a capped, personal-data-free `events` list as the audit trace. Everything ships off (`FOLLOW_SIGNUP`, `FOLLOW_MAILS_ENABLED`, `FOLLOW_DIGEST_ENABLED`); switching on is a separate PR and deploy after the dry run. Details: [follow-subscriptions.md](follow-subscriptions.md).
- **Follow tags and cities switched on (2026-11-29, maintainer: "why switched off").** `FOLLOW_SIGNUP` now defaults to on in `deploy/go-api/configure_environment.py` (`FOLLOW_SIGNUP: false` opts out), `FOLLOW_MAILS_ENABLED` and `FOLLOW_DIGEST_ENABLED` default to on in Flask (`=0` switches off), Apache routes `GET /seuraa` to the React host, the footer links to it, and `provision_public_indexes` creates the unique e-mail index on every deploy (the collection is new and empty). Digests go only to double-confirmed addresses. Revert: see the Revert section of `docs/follow-subscriptions.md`.
- **Bark case alerts on by default (2026-11-29, maintainer go via coordinator).** After PR #1490 and an independent visual review (SHIP, form moved to its own row with a card and chevron), the code default for `BARK_CASE_ALERTS_ENABLED` is on, like the other case notice switches. Nothing is sent to anyone who has not saved their own Bark key; `0`/`false`/`no`/`off` in the Flask environment is the rollback.
- **Bark for city admin applications and late moderation reviews (2026-11-29, coordinator follow-up).** Job `deliver_admin_alerts` pushes to admins who already saved a Bark key: new city admin applications go to those who may view the case; reviews past the two-working-day target go to opted-in global admins, and past the five-working-day limit again as time-sensitive. Pushes are claimed once per event and admin in `admin_alert_events`; no retry. Text has no demonstration or person data. `BARK_CASE_ALERTS_ENABLED=0` is the rollback. See `docs/admin-notifications.md`.
- **One notification preferences page for admins (2026-11-29, coordinator follow-up).** E-mail opt-in, Bark key and SMS number with verification live together on `/admin/case/notifications/`; the case list only links to it. No new switch: the page follows the existing ones (`CASE_NOTIFICATION_EMAILS_ENABLED`, `BARK_CASE_ALERTS_ENABLED`, `SMS_GATEWAY_ENABLED`). Verifying a number also turns SMS case notices on. Revert the PR to restore the old inline controls.
- **Case questions switched on, with closing and recovery rules (2026-11-29, maintainer go via coordinator, issue #976).** `CASE_QUESTIONS_ENABLED` now defaults to on; `0`/`false`/`no`/`off` is the rollback. Three open points settled with reversible defaults. Retention: the correspondence follows the case data, kept until the case is closed and then pseudonymised by the same retention rules. A forwarded link: shows only that case's question thread and status, never other personal data, and stops working when the case closes (`closed`, 410), whatever its 30-day age. Recovery: a reporter with an expired or replaced link presses "Lähetä uusi linkki sähköpostiini" (`POST /api/case-answer/new-link`), which mails a fresh link only to the address already on the case, at most once an hour per case and 5 an hour per client, records it in the case history and replaces earlier links. A link a handler revoked is not renewable this way, and a closed case gets none. Also: the page says "replaced" instead of "invalid" for a rotated link, the own-answer block keeps a visible border in dark mode, and the error alert scrolls clear of the sticky header.
- **Case-question security follow-ups (2026-11-29, coordinator request after #1569).** New answer links are `/vastaa#<token>`: the token sits in the URL fragment, so no browser sends it to Apache, access logs or referrers; the page reads it in the browser and still sends it only in POST bodies. Older `/vastaa/<token>` mails keep working (the Apache rule and the React route accept both). Sending a question or a new link takes a 30-second per-case lock (`cases.meta.link_lock`), so two parallel sends cannot both pass the daily limit or duplicate check; the loser answers `busy`. When a delivered mail job cannot be deleted from `email_queue` and is only marked sent, its body and html lose the link token. Dead letters keep the link so an admin can requeue them; the link expires after 30 days. Revert: the lock and scrub are inert code paths; restoring `PAGE_PATH = "/vastaa/"` returns links to the path form.
- **Cancelled demonstrations refresh the public cache (2026-11-30, coordinator go).** The Go public read cache is versioned on `updated_at`, and a cancellation, a cancellation request and a restore did not set it, so the public page kept showing the old state (found in the English UI review). The code sets it now (#1598). A one-time background job `touch_cancelled_demos` sets `updated_at` on demonstrations whose newest cancellation event is newer than it, one audited update each; ids and count go to one `admin_logs` row and a marker in `maintenance_markers`, then it does nothing. Switch off: `TOUCH_CANCELLED_DEMOS_DISABLED=1`; `--dry-run` counts.
- **Cancel, request and restore drop the demonstration from the Go and Redis caches (2026-11-30, coordinator go).** The event page took 16 minutes locally (up to about 30 in production) to show a cancellation. Flask now posts the id to a loopback-only Go route right after saving; Go drops the in-process detail entry and clears its Redis response namespace. Token: keyed hash of `SECRET_KEY`, label `moso-public-cache-invalidate-v1`; route off without the token; `GO_CACHE_INVALIDATE: false` opts out. Cloudflare purge is not done (needs a zone token from the maintainer); until then an edge-cached copy can live for its `s-maxage` (15 minutes for details).
- **English switched on for the public site (2026-11-30, coordinator go after a separate visual review).** `REVIEWED_PUBLIC_LOCALES = ("en",)` in `config.py` publishes English. The Flask catalog and the React copy were drafted with AI from the Finnish text, then fixed over eight review rounds (2-8) by separate Mac reviewers until round 9 said SHIP (main 45bfa726, removal link states, 1280 and 390 px). Real production bugs found on the way were fixed first (cancelled events staying active, spoofable cancel banner, cache delay). Roll back by setting `BABEL: HIDE_REVIEWED_LOCALES: true` in `config.yaml` or by reverting this change. Known gaps, not blocking: follow mails are Finnish only, bio and account-deletion refusals are Finnish, a possible Cloudflare edge copy of cancelled pages.
- **Automatic production rollback; no approval click on production (2026-12-01, maintainer).** A failed deploy or public health check rolls production back to the last revision the host verified, through the same forced SSH command (`rollback <failed sha>`: the SHA names the failed release, and the host chooses the target from its receipt). The run stays failed and the fix goes forward on `main`. This relaxes the 13 Nov monotonic rule only for that one step back; index and data changes are never reversed. The `production` environment needs no reviewer; the main-only branch policy stays. The paths that still need explicit maintainer approval stay listed in docs/development-workflow.md; there is no CODEOWNERS file, because the repository has one maintainer, and agents do not enable auto-merge on PRs that touch those paths. Revert: remove the rollback steps from `production-deploy.yml` and re-install the previous forced command.
