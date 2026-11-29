# Hallinto contract: SMS login code exception (`sms_login_exception_v1`)

Draft v1, 29.11.2026. Decision Olivia, 29.11.2026: SMS costs money, so **no account** gets SMS login codes by itself. Admins and ordinary users alike get them only as an exception for a special reason, decided in Hallinto (an asia with a verified decision). `god` never gets them. Hallinto step-up never accepts SMS.

## State on Flask (this PR)

`users.sms_login_exception`:

```
{decision_id, decision_revision, reason (<= 300 chars, one line), granted_at,
 granted_by (verifier account id), valid_until, status: "live" | "revoked" | "frozen"}
```

`utils/sms_gateway.exception_live` reads it: live only while `status == "live"`, `decision_id` is set and `valid_until` is ahead (expiry on read, no job). `code_login_allowed` also needs a verified phone number and refuses `god`. Both `POST /users/auth/sms_code` and the code check at login use it. Nothing in Flask writes the record yet.

## Still to build (Flask write path, then Hallinto side)

Same trust model as org rights and city grants (see `org-admin/hallinto-org-approval-right-contract.md`): mTLS + `X-Hallinto-Proxy-Secret`, actor proof from `/admin/hallinto/approve` (passkey or password+TOTP, 15 min), Ed25519 attestation over the canonical intent digest, idempotency key, `expected_state`, receipts. Base path `/internal/hallinto/v1`. Behind `SMS_LOGIN_EXCEPTION_HALLINTO_ENABLED` (default off, 404 when off).

1. `POST /sms-login-exceptions`, `Idempotency-Key` = `grant_id`. Proof action `sms_login_exception_v1`, attestation context `"hallinto-sms-login-exception-v1-attestation\n"`. Body: `grant_id`, `account_id` (24 hex), `decision_id`, `decision_revision`, `reason`, `valid_until` (UTC RFC 3339 `Z`, at most 90 days ahead), `expected_state`, `authority_attestation`. `expected_state` digests the account's phone number verification, role bundle and current exception. Refused (`422 unsupported_scope`, no write): account missing or inactive, no verified number, `god`, a live exception already held, `valid_until` out of range. Writes the record above and mails the account.
2. `POST /sms-login-exceptions/{grant_id}/end` (`kind`: `revoke` or `freeze`), proof action `sms_login_exception_end_v1`. Ends at once. Nobody ends their own.
3. Read: `GET /sms-login-exceptions/{account_id}` returns status, valid_until, decision id, and this month's SMS count for that account (cost view).

Hallinto side: a form (asia) "SMS-kirjautumiskoodin poikkeus" with the account, reason and period; decision and verification as for other appointments; then the same approval page and send step as other Flask orders. The deciding body is the one that decides account access exceptions (Olivia wrote "OT": confirm the group in Hallinto before filing). Grant on the web is only by this path; no admin page writes the record.

## Login button

The React login screen shows "Lähetä koodi tekstiviestillä" only when the account has a live exception. `POST /users/auth/sms_code` already answers the same `{"sent": false}` for everyone else, so the button needs a way to know: `/users/auth/2fa_check` answers `sms_available` (only after the password check passed, only for MFA accounts).
