# SMS gateway on old Android phones

Status: server side built behind `SMS_GATEWAY_ENABLED` (default off). Phones, SIM
and credentials are set up by the maintainer; code never creates credentials.

## What it is for

1. **Admin notices.** An admin who opts in gets one text per new case that waits
   on them (text: case number, type label, link; no personal data). At most 5 a day.
2. **Phone verification.** A signed-in user proves a number with a 6-digit code.
3. **Login code fallback** (own flag `SMS_LOGIN_CODES_ENABLED`, needs the gateway
   flag too). For ordinary accounts that have MFA on but cannot use their
   authenticator app. After the password step, `POST /users/auth/sms_code` texts a
   6-digit code (5 minutes, 3 tries, one a minute); the normal code field accepts
   it as well as the TOTP code. The route spends one of the pending login's 5
   bounded attempts per call. `code_login_allowed` refuses every account with a
   site role, global rights or an admin flag: SIM swaps make SMS too weak for
   them, and Hallinto step-up stays passkey or password plus TOTP. Maintainer
   go: Olivia, 29 Nov 2026 ("for 2fa codes if the user can't use OTP").
   Open: the React login screen has no "send code by SMS" button yet (needs
   visual review), and SMS cannot be the only second factor.

## Architecture

`sms_outbox` (one row per message, id `<purpose>:<key>`, so reruns never double
send) -> background job `deliver_sms` (every minute) -> phones in the order of
`SMS_GATEWAY_PHONES`. A phone that fails 3 times in a row sits out for 5 minutes;
the next phone is tried at once (failover). A message is retried with growing
back-off up to its purpose limit, then marked `failed`.

Phones run [SMS Gateway for Android](https://github.com/capcom6/android-sms-gateway)
in **local server** mode. We call `POST <url>/messages` with HTTP basic auth and
`{"textMessage":{"text":...},"phoneNumbers":[...]}`. The path is configurable
(`SMS_GATEWAY_<NAME>_PATH`) because the local-mode prefix was not confirmed from
documentation: check the phone's own `/docs` page when setting it up.
Delivery receipts (webhooks `sms:delivered`, signed with HMAC-SHA256) are a
later step; today `sent` means the phone accepted it.

Reach: phones join the tailnet (outbound only). The server calls the phone; the
phone never gets a path into our network. Restrict the tailnet ACL so the phone
accepts connections only from moso-prod and can reach nothing else.

## Abuse and cost protection (SMS pumping)

- Numbers come only from accounts. No public form can trigger an SMS.
- Finnish mobile numbers only (`+3584x`, `+35850`); `SMS_ALLOWED_PREFIXES` widens it.
- Per user per day: case notices 5, verification 3, login codes 6.
- A number gets at most 2 verification codes a day from the whole site.
- Global cap 200 messages a day. Hitting it logs a warning.
- Codes expire (verification 10 min, login 5 min), 5 tries, stored only as keyed hash.
- Queue refuses to work without `SMS_HASH_PEPPER`.

## Data, audit and retention

- Phone number: `users.phone = {number, verified_at}`, pending code in
  `users.phone_pending`. Opt-in flag `users.sms_case_notices`. `remove_number`
  deletes all three; account deletion must call it (follow-up: add to the
  erasure job together with the settings page).
- Outbox keeps text and number only while queued. On sent, failed or expired both
  are erased; kept: user id, purpose, keyed hash of the number, state, phone name,
  attempts and a history of the last 20 events. All writes go through the
  audited Mongo client, so the audit trail records them.
- Retention of outbox rows: not set yet; propose 12 months with the other logs
  (needs the maintainer's go and a privacy-notice line before switch-on).

## Environment (set by the maintainer)

```
SMS_GATEWAY_ENABLED=1
SMS_HASH_PEPPER=<random secret, outside the database>
SMS_GATEWAY_PHONES=phone1,phone2
SMS_GATEWAY_PHONE1_URL=http://<tailnet name or IP>:8080
SMS_GATEWAY_PHONE1_USER=...
SMS_GATEWAY_PHONE1_PASSWORD=...
SMS_GATEWAY_PHONE1_SIM=1        # optional
```

## Phone setup (maintainer)

1. Insert the SIM, switch off its PIN, and test one SMS by hand. Check the
   plan allows many messages a day (a flat-rate SMS plan).
2. Install the app from F-Droid or GitHub releases (not from random APKs).
3. In the app: enable *Local server*, set a username and a long random password.
4. Settings: exclude the app from battery optimisation, allow autostart, keep
   the phone on a charger. Set the app's message limit (Settings, Messages,
   Limits) to about 30 a day as a second cap.
5. Install Tailscale, join the tailnet, give the phone a tag with the ACL above.
6. Open `http://<phone>:8080/docs` from moso-prod, confirm the send path, then
   put the values in the environment and flip the flag by PR and deploy.
7. Test: opt in an own admin account, create a test case, expect one SMS.

## Not done yet

The login button in React, delivery webhooks, a settings page for adding a number and opting in (React for
public, Flask admin for admins), outbox retention,
erasure hook, a health card for phones (state is in `sms_phone_state`).
