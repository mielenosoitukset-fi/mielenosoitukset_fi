# Hallinto contract: SMS login code exception (`sms_login_exception_v1`)

Draft v2, 29.11.2026. Decision Olivia, 29.11.2026: SMS costs money, so **no account** gets SMS login codes by itself. Admins and ordinary users alike get them only as an exception for a special reason, decided in Hallinto (an asia with a verified decision). `god` never gets them. Hallinto step-up never accepts SMS.

## State on Flask (this PR)

`users.sms_login_exception`:

```
{decision_id, decision_revision, reason (<= 300 chars, one line), granted_at,
 granted_by (verifier account id), valid_until, status: "live" | "revoked" | "frozen"}
```

`utils/sms_gateway.exception_live` reads it: live only while `status == "live"`, `decision_id` is set and `valid_until` is ahead (expiry on read, no job). `code_login_allowed` also needs a verified phone number and refuses `god`. Both `POST /users/auth/sms_code` and the code check at login use it. Only the Hallinto routes below write it.

## Flask write path (built, `admin/sms_exceptions.py`)

Same trust model as org rights and city grants (see `org-admin/hallinto-org-approval-right-contract.md`): mTLS + `X-Hallinto-Proxy-Secret`, actor proof from `/admin/hallinto/approve` (passkey or password+TOTP, 15 min), Ed25519 attestation over the canonical intent digest, idempotency key, `expected_state`, receipts. Base path `/internal/hallinto/v1`. Behind `SMS_LOGIN_EXCEPTION_HALLINTO_ENABLED` (default off, every route and the approval page answer 404 when off). Turn on only by PR and deploy.

1. `POST /sms-login-exceptions`, `Idempotency-Key` = `grant_id`. Proof action `sms_login_exception_v1`, attestation context `"hallinto-sms-login-exception-v1-attestation\n"`. Body (exact set): `grant_id`, `exception` (constant `"sms_login_code"`, tells the approval page what this is), `account_id` (24 hex), `decision_id`, `decision_revision` (int >= 1), `reason` (1-300 chars, one line), `valid_until` (UTC RFC 3339 `Z`, ahead, at most 90 days), `expected_state`, `authority_attestation`. `expected_state` digests the account's role, active flag, phone verification and current exception; a changed account gives `409 stale_state`. Refused (`422 unsupported_scope`, no write): account missing or inactive, no verified number, role `god`, a live exception already held, `valid_until` out of range. The actor can never be the account itself (`403 denied`). Writes the record and mails the account (best effort).
   Approval page: `/admin/hallinto/approve?r=<base64url JSON of the body without expected_state and attestation>&state=<16-128 chars>`; the fragment returns `state`, `proof` and `expected_state`.
2. `POST /sms-login-exceptions/{grant_id}/end`, proof action `sms_login_exception_end_v1`, context `"hallinto-sms-login-exception-end-v1-attestation\n"` (a grant signature never ends one). Body: `grant_id` (= path), `exception`, `kind` (`revoke` or `freeze`), `account_id`, `decision_id`, `decision_revision`, `authority_attestation`. No `expected_state`. Ends at once; idempotent; an older grant that a newer one replaced is a confirmed no-op and never touches the newer one. Nobody ends their own (`403`). Unknown grant: `422`.
3. `GET /sms-login-exceptions/{account_id}` (workload identity only, changes nothing): `{account_id, exception, status (live|expired|revoked|frozen|none), grant_id, decision_id, valid_until, ended_at, ended_reason, has_verified_number, sms_this_month, sms_all_accounts_this_month}`. The counts are login-code texts this Helsinki month: the cost view. No phone number is ever returned.

Receipt `effective`: `{account_id, exception, status[, valid_until]}`. Hallinto confirms a grant when `status` is `live`, an end when it is not. Ended records move to `users.sms_login_exception_history` when a new grant replaces them. Every write goes through the audited client and the operation journal (account key `sms-exception:<account id>`).

## Hallinto side

The deciding body is **OT, Operatiivinen toimintakunta** (Olivia, 29.11.2026). Asia type "SMS-kirjautumiskoodin poikkeus": account, reason and period (at most 90 days) in the case; decision and verification as for other appointments; then the approval page and send step as for other Flask orders. Grant on the web is only by this path; no admin page writes the record.

## Login button

The React login screen shows "Lähetä koodi tekstiviestillä" only when the account has a live exception. `POST /users/auth/sms_code` already answers the same `{"sent": false}` for everyone else, so the button needs a way to know: `/users/auth/2fa_check` answers `sms_available` (only after the password check passed, only for MFA accounts).
