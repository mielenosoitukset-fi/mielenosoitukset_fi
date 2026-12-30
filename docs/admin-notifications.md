# Admin notifications

Inventory (29 Nov 2026) and the Bark channel.

## Channels today

| Channel | Where | Who | Opt-in |
| --- | --- | --- | --- |
| Site inbox (bell) | `utils/notifications.py`, `utils/case_notifications.py` | admins who may view the case (`case_scope_query`) | none |
| E-mail | `case_notifications` (queued, one per admin) | global case admins always, city/org admins | `users.case_notice_emails` |
| Bark push | `utils/admin_alerts.py` | admins who saved a device key | `users.bark_key` + `users.bark_case_alerts` |
| SMS | PR #1484 (`utils/sms_gateway.py`) | admins who opted in | `users.sms_case_notices` |

## Events

Every new case notifies through the channels above: new demonstration, demo
error report, demo edit suggestion, organisation edit request, cancellation
request, support ticket (suggestions become cases, so they are covered).
Separate existing flows: `city_review` inbox notice, city admin applications
(national team), overdue moderation reviews (`notify_overdue_moderation_reviews`),
CITY-02 outbox alerts.

## Bark

- Switch: `BARK_CASE_ALERTS_ENABLED` (on by default since 29 Nov 2026; set it to `0`/`false`/`no`/`off` to switch the channel off; it only acts for admins who saved a key). Server: `BARK_URL`/`BARK_API_BASE`, https only, default `https://api.day.app`.
- Urgency: `demo_cancellation_request` and `demo_error_report` send `timeSensitive`; the rest `active`.
- Privacy: push carries case number, type label and case link only. The device key is a credential: stored on the admin's own account, never shown again, never logged.
- Delivery: one attempt when the inbox notice is first created, capped at 20 pushes per admin per hour. Failure is logged by exception type and shown as `bark: false` in the case's `notified_users`. Inbox and e-mail remain the reliable record.
- Rollback: unset the switch.

## Other Bark events (job `deliver_admin_alerts`, every 5 minutes)

- New city admin application: pushed to opted-in admins who may view the case (`case_recipients`). The national-team inbox notice stays as is.
- OT moderation review past the two-working-day target: ordinary push to opted-in global admins. Past the five-working-day limit: one more, time-sensitive. Text names no demonstration or person; the link opens the demonstration review page.
- Each push is claimed in `admin_alert_events` (one row per event and admin) before it is sent, so a rerun never pushes twice and a failed push is not retried. The 20-per-hour cap counts these claims.
- Hallinto decides who may review; the push goes to global admins who opted in, because Flask cannot see the Hallinto roster.

## Shared preferences page

`/admin/case/notifications/` ("Ilmoitusasetukset", linked from the case list) holds all
three channels on one page: e-mail opt-in (city admins; global case admins always get
mail), the Bark key, and SMS (type number, confirm the 6-digit code, switch on or off,
remove number). The e-mail and Bark controls moved there from the case list, so each
action has one place. SMS uses `utils/sms_gateway.py` and is hidden (404) unless
`SMS_GATEWAY_ENABLED` is on. The page only touches the signed-in admin's own account and
shows the number masked.

## Not done

Retry queue for pushes.
