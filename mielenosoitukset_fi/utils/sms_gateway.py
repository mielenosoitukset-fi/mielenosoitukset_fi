"""SMS through our own Android phones (self-hosted gateway), behind a flag.

Design and operations: ``docs/sms-gateway.md``. Summary:

* Off unless ``SMS_GATEWAY_ENABLED`` is ``1``/``true``/``on`` (default off).
* Phones run the open-source "SMS Gateway for Android" app in local-server mode.
  We call each phone over the private network with HTTP basic auth, in order,
  and move to the next phone when one fails (failover with a cooldown).
* Everything goes through the ``sms_outbox`` collection: one row per message,
  a unique key so a rerun never sends twice, a history of every state change.
* Numbers are only taken from accounts that proved the number with a code. The
  number never comes from a public form, so a bot cannot make us text strangers.
* Hard caps (per user per day, per purpose, global per day) and a Finnish-only
  number allowlist keep SMS pumping and a runaway job cheap.
* Message text is stored only while the message is queued. After delivery or
  expiry the text and the number are erased from the outbox row; only a keyed
  hash of the number and the outcome stay for the audit trail.

Credentials are never created by code: the phone URLs and passwords come from the
environment (see ``phones_from_env``).
"""
import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta

import requests
from pymongo import ReturnDocument

from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.system_teams import active_account
from mielenosoitukset_fi.utils.time_utils import utcnow

ENV_FLAG = "SMS_GATEWAY_ENABLED"
LOGIN_ENV_FLAG = "SMS_LOGIN_CODES_ENABLED"
ON_VALUES = {"1", "true", "yes", "on"}

OUTBOX = "sms_outbox"
PHONE_STATE = "sms_phone_state"

# Purposes. Each has its own daily cap per user; codes expire quickly.
CASE_NOTICE = "case_notice"
VERIFY = "verify"
LOGIN_CODE = "login_code"
PURPOSES = {
    CASE_NOTICE: {"per_user_day": 5, "ttl": timedelta(hours=6), "max_attempts": 5},
    VERIFY: {"per_user_day": 3, "ttl": timedelta(minutes=10), "max_attempts": 3},
    LOGIN_CODE: {"per_user_day": 6, "ttl": timedelta(minutes=5), "max_attempts": 3},
}
GLOBAL_PER_DAY = 200
# One number may receive at most this many verification codes a day from the whole site.
VERIFY_PER_NUMBER_DAY = 2

CODE_TTL = timedelta(minutes=10)
CODE_MAX_TRIES = 5
PHONE_FAIL_LIMIT = 3
PHONE_COOLDOWN = timedelta(minutes=5)
RETRY_BACKOFF = timedelta(minutes=2)
HISTORY_LIMIT = 20
CASE_URL = "https://mielenosoitukset.fi/admin/case/{}/"

# Finnish mobile numbers only by default. SMS_ALLOWED_PREFIXES="+358,+46" widens it.
DEFAULT_PREFIXES = ("+358",)
_E164 = re.compile(r"^\+[1-9][0-9]{7,14}$")
_FI_MOBILE = re.compile(r"^\+358(4[0-9]|50)[0-9]{5,8}$")


def is_enabled(environ=None):
    environ = os.environ if environ is None else environ
    return str(environ.get(ENV_FLAG, "")).strip().lower() in ON_VALUES


def login_codes_enabled(environ=None):
    """Login code fallback needs the gateway flag and its own flag (both default off)."""
    environ = os.environ if environ is None else environ
    return is_enabled(environ) and str(environ.get(LOGIN_ENV_FLAG, "")).strip().lower() in ON_VALUES


def allowed_prefixes(environ=None):
    environ = os.environ if environ is None else environ
    raw = str(environ.get("SMS_ALLOWED_PREFIXES", "")).strip()
    return tuple(p.strip() for p in raw.split(",") if p.strip()) or DEFAULT_PREFIXES


def normalize_number(raw, environ=None):
    """Return the number as E.164 or ``None`` when it is not an allowed mobile number."""
    text = re.sub(r"[\s().-]", "", str(raw or ""))
    if text.startswith("00"):
        text = "+" + text[2:]
    elif text.startswith("0") and not text.startswith("00"):
        text = "+358" + text[1:]
    if not _E164.match(text):
        return None
    prefixes = allowed_prefixes(environ)
    if not any(text.startswith(p) for p in prefixes):
        return None
    if text.startswith("+358") and not _FI_MOBILE.match(text):
        return None
    return text


def _pepper(environ=None):
    environ = os.environ if environ is None else environ
    return str(environ.get("SMS_HASH_PEPPER", "")).encode() or None


def keyed_hash(value, environ=None):
    """Keyed hash for numbers and codes; ``None`` without a pepper (then nothing is stored)."""
    pepper = _pepper(environ)
    if pepper is None:
        return None
    return hmac.new(pepper, str(value).encode(), hashlib.sha256).hexdigest()


def mask(number):
    return f"{number[:4]}…{number[-2:]}" if number and len(number) > 6 else "…"


# --- phones -----------------------------------------------------------------

def phones_from_env(environ=None):
    """Phones named in ``SMS_GATEWAY_PHONES`` (comma list, in failover order).

    For each name ``P``: ``SMS_GATEWAY_P_URL`` (base URL, no trailing path),
    ``SMS_GATEWAY_P_USER`` and ``SMS_GATEWAY_P_PASSWORD``. Optional
    ``SMS_GATEWAY_P_SIM`` (1-3) and ``SMS_GATEWAY_P_PATH`` (default ``/messages``).
    """
    environ = os.environ if environ is None else environ
    phones = []
    for name in [n.strip() for n in str(environ.get("SMS_GATEWAY_PHONES", "")).split(",") if n.strip()]:
        key = re.sub(r"[^A-Za-z0-9]", "_", name).upper()
        url = str(environ.get(f"SMS_GATEWAY_{key}_URL", "")).strip().rstrip("/")
        user = str(environ.get(f"SMS_GATEWAY_{key}_USER", ""))
        password = str(environ.get(f"SMS_GATEWAY_{key}_PASSWORD", ""))
        if not (url.startswith(("http://", "https://")) and user and password):
            logger.warning("SMS phone %s is not fully configured; skipped", name)
            continue
        sim = str(environ.get(f"SMS_GATEWAY_{key}_SIM", "")).strip()
        phones.append({
            "name": name, "url": url, "user": user, "password": password,
            "sim": int(sim) if sim in {"1", "2", "3"} else None,
            "path": str(environ.get(f"SMS_GATEWAY_{key}_PATH", "/messages")) or "/messages",
        })
    return phones


def _phone_usable(db, phone, now):
    state = db[PHONE_STATE].find_one({"_id": phone["name"]}) or {}
    until = state.get("cooldown_until")
    return not (until and until > now)


def _phone_result(db, phone, ok, now, reason=None):
    if ok:
        db[PHONE_STATE].update_one({"_id": phone["name"]}, {"$set": {
            "failures": 0, "last_ok": now, "cooldown_until": None}}, upsert=True)
        return
    state = db[PHONE_STATE].find_one_and_update(
        {"_id": phone["name"]},
        {"$inc": {"failures": 1}, "$set": {"last_failure": now, "last_reason": reason}},
        upsert=True, return_document=ReturnDocument.AFTER)
    if (state or {}).get("failures", 0) >= PHONE_FAIL_LIMIT:
        db[PHONE_STATE].update_one({"_id": phone["name"]}, {"$set": {
            "cooldown_until": now + PHONE_COOLDOWN, "failures": 0}})


def send_via_phone(phone, number, text, post=requests.post):
    """POST one text message to one phone. Returns ``(ok, reason)``; never raises."""
    body = {"textMessage": {"text": text}, "phoneNumbers": [number]}
    if phone.get("sim"):
        body["simNumber"] = phone["sim"]
    try:
        response = post(phone["url"] + phone["path"], json=body,
                        auth=(phone["user"], phone["password"]),
                        timeout=(3, 10), allow_redirects=False)
    except requests.RequestException:
        return False, "unreachable"
    if response.status_code in (200, 201, 202):
        return True, None
    return False, f"http_{response.status_code}"


# --- outbox -----------------------------------------------------------------

def _day_start(now):
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _event(row_id, db, kind, now, **extra):
    db[OUTBOX].update_one({"_id": row_id}, {"$push": {
        "history": {"$each": [{"at": now, "event": kind, **extra}], "$slice": -HISTORY_LIMIT}}})


def verified_number(user_doc):
    phone = (user_doc or {}).get("phone") or {}
    if phone.get("verified_at") and phone.get("number"):
        return phone["number"]
    return None


def enqueue(db, user_doc, purpose, text, key, *, number=None, environ=None, now=None):
    """Queue one message. Returns the outbox id, or ``None`` with the reason recorded.

    ``key`` makes the call idempotent: the same key never queues twice.
    ``number`` overrides the stored number only for verification codes.
    """
    now = now or utcnow()
    if not is_enabled(environ) or purpose not in PURPOSES:
        return None
    if not active_account(user_doc):
        return None
    target = number if purpose == VERIFY else verified_number(user_doc)
    target = normalize_number(target, environ)
    if not target:
        return None
    number_hash = keyed_hash(target, environ)
    if number_hash is None:
        logger.warning("SMS_HASH_PEPPER missing; SMS not queued")
        return None
    caps = PURPOSES[purpose]
    since = _day_start(now)
    user_id = user_doc["_id"]
    if db[OUTBOX].count_documents({"user_id": user_id, "purpose": purpose, "created_at": {"$gte": since}}) >= caps["per_user_day"]:
        return None
    if db[OUTBOX].count_documents({"created_at": {"$gte": since}}) >= GLOBAL_PER_DAY:
        logger.warning("SMS global daily cap reached")
        return None
    if purpose == VERIFY and db[OUTBOX].count_documents(
            {"purpose": VERIFY, "number_hash": number_hash, "created_at": {"$gte": since}}) >= VERIFY_PER_NUMBER_DAY:
        return None
    row_id = f"{purpose}:{key}"
    result = db[OUTBOX].update_one({"_id": row_id}, {"$setOnInsert": {
        "user_id": user_id, "purpose": purpose, "to": target, "text": text,
        "number_hash": number_hash, "state": "queued", "attempts": 0,
        "created_at": now, "next_try": now, "expires_at": now + caps["ttl"],
        "history": [{"at": now, "event": "queued"}],
    }}, upsert=True)
    return row_id if result.upserted_id is not None else None


def _erase(db, row_id, state, now, reason=None, phone=None):
    db[OUTBOX].update_one({"_id": row_id}, {
        "$set": {"state": state, "finished_at": now, "phone": phone, "reason": reason},
        "$unset": {"to": "", "text": ""},
    })
    _event(row_id, db, state, now, **({"reason": reason} if reason else {}), **({"phone": phone} if phone else {}))


def deliver_pending(db, environ=None, now=None, limit=50, post=requests.post):
    """Send queued messages through the first usable phone. Returns counts."""
    now = now or utcnow()
    counts = {"sent": 0, "failed": 0, "expired": 0, "retry": 0}
    if not is_enabled(environ):
        return counts
    phones = phones_from_env(environ)
    rows = db[OUTBOX].find({"state": "queued", "next_try": {"$lte": now}}).sort("created_at", 1).limit(limit)
    for row in list(rows):
        if row["expires_at"] <= now:
            _erase(db, row["_id"], "expired", now)
            counts["expired"] += 1
            continue
        # Claim the row so a second worker cannot send it too.
        claimed = db[OUTBOX].update_one({"_id": row["_id"], "state": "queued", "attempts": row["attempts"]},
                                        {"$set": {"state": "sending"}, "$inc": {"attempts": 1}})
        if not claimed.modified_count:
            continue
        ok, reason, used = False, "no_phone", None
        for phone in phones:
            if not _phone_usable(db, phone, now):
                continue
            ok, reason = send_via_phone(phone, row["to"], row["text"], post=post)
            _phone_result(db, phone, ok, now, reason)
            if ok:
                used = phone["name"]
                break
        attempts = row["attempts"] + 1
        if ok:
            _erase(db, row["_id"], "sent", now, phone=used)
            counts["sent"] += 1
        elif attempts >= PURPOSES[row["purpose"]]["max_attempts"]:
            _erase(db, row["_id"], "failed", now, reason=reason)
            counts["failed"] += 1
        else:
            db[OUTBOX].update_one({"_id": row["_id"]}, {"$set": {
                "state": "queued", "next_try": now + RETRY_BACKOFF * attempts}})
            _event(row["_id"], db, "retry", now, reason=reason)
            counts["retry"] += 1
    return counts


# --- phone verification and codes ------------------------------------------

def _code():
    return f"{secrets.randbelow(1_000_000):06d}"


def start_verification(db, user_doc, raw_number, environ=None, now=None):
    """Send a code to the typed number. Stores only a keyed hash of the code."""
    now = now or utcnow()
    number = normalize_number(raw_number, environ)
    if not number or not is_enabled(environ):
        return False
    code = _code()
    code_hash = keyed_hash(f"{user_doc['_id']}:{number}:{code}", environ)
    if code_hash is None:
        return False
    text = f"Mielenosoitukset.fi vahvistuskoodi: {code}. Älä kerro sitä kenellekään."
    row_id = enqueue(db, user_doc, VERIFY, text, f"{user_doc['_id']}:{secrets.token_hex(6)}",
                     number=number, environ=environ, now=now)
    if row_id is None:
        return False
    db.users.update_one({"_id": user_doc["_id"]}, {"$set": {"phone_pending": {
        "number": number, "code_hash": code_hash, "expires_at": now + CODE_TTL, "tries": 0}}})
    return True


def confirm_verification(db, user_doc, code, environ=None, now=None):
    now = now or utcnow()
    fresh = db.users.find_one({"_id": user_doc["_id"]}, {"phone_pending": 1}) or {}
    pending = fresh.get("phone_pending")
    if not pending or pending["expires_at"] <= now or pending["tries"] >= CODE_MAX_TRIES:
        return False
    db.users.update_one({"_id": user_doc["_id"]}, {"$inc": {"phone_pending.tries": 1}})
    expected = keyed_hash(f"{user_doc['_id']}:{pending['number']}:{str(code).strip()}", environ)
    if expected is None or not hmac.compare_digest(expected, pending["code_hash"]):
        return False
    db.users.update_one({"_id": user_doc["_id"]}, {
        "$set": {"phone": {"number": pending["number"], "verified_at": now}},
        "$unset": {"phone_pending": ""}})
    return True


def remove_number(db, user_id):
    db.users.update_one({"_id": user_id}, {"$unset": {
        "phone": "", "phone_pending": "", "sms_case_notices": ""}})


def exception_live(user_doc, now=None):
    """A Hallinto decision that lets this privileged account use SMS login codes.

    Stored at ``users.sms_login_exception`` only by the Hallinto grant route
    (``docs/sms-login-exception-contract.md``): ``{decision_id, decision_revision,
    reason, granted_at, granted_by, valid_until, status}``. Live while ``status`` is
    ``live`` and ``valid_until`` is ahead; expiry is checked on every read.
    """
    row = (user_doc or {}).get("sms_login_exception")
    if not isinstance(row, dict) or row.get("status") != "live":
        return False
    until = row.get("valid_until")
    return bool(until and until > (now or utcnow()) and row.get("decision_id"))


def code_login_allowed(user_doc, now=None):
    """SMS login codes cost money, so every account needs a live Hallinto exception.

    Olivia, 29 Nov 2026: special reasons only, for everyone, decided in Hallinto
    (``exception_live``). No self-serve SMS second factor. ``god`` never gets it,
    and Hallinto step-up never accepts SMS.
    """
    if not user_doc or not verified_number(user_doc) or user_doc.get("role") == "god":
        return False
    return exception_live(user_doc, now)


LOGIN_CODES = "sms_login_codes"
LOGIN_CODE_TTL = timedelta(minutes=5)
LOGIN_CODE_MIN_GAP = timedelta(seconds=60)
LOGIN_CODE_MAX_TRIES = 3


def send_login_code(db, user_doc, environ=None, now=None):
    """Text a one-time login code to the account's verified number.

    Only for accounts that pass ``code_login_allowed``; at most one code a minute.
    Returns True when a message was queued. The caller must already hold a live
    password-verified pending-MFA proof.
    """
    now = now or utcnow()
    if not login_codes_enabled(environ) or not code_login_allowed(user_doc) or not active_account(user_doc):
        return False
    held = db[LOGIN_CODES].find_one({"_id": user_doc["_id"]})
    if held and held["sent_at"] + LOGIN_CODE_MIN_GAP > now:
        return False
    code = _code()
    code_hash = keyed_hash(f"login:{user_doc['_id']}:{code}", environ)
    if code_hash is None:
        return False
    text = f"Mielenosoitukset.fi kirjautumiskoodi: {code}. Älä kerro sitä kenellekään."
    row_id = enqueue(db, user_doc, LOGIN_CODE, text, f"{user_doc['_id']}:{secrets.token_hex(6)}",
                     environ=environ, now=now)
    if row_id is None:
        return False
    db[LOGIN_CODES].replace_one({"_id": user_doc["_id"]}, {
        "_id": user_doc["_id"], "code_hash": code_hash, "sent_at": now,
        "expires_at": now + LOGIN_CODE_TTL, "tries": 0}, upsert=True)
    return True


def verify_login_code(db, user_doc, code, environ=None, now=None):
    """Check a login code once; every check counts as a try, success burns the code."""
    now = now or utcnow()
    if not login_codes_enabled(environ) or not code_login_allowed(user_doc):
        return False
    held = db[LOGIN_CODES].find_one_and_update(
        {"_id": user_doc["_id"], "expires_at": {"$gt": now}, "tries": {"$lt": LOGIN_CODE_MAX_TRIES}},
        {"$inc": {"tries": 1}})
    if not held:
        return False
    expected = keyed_hash(f"login:{user_doc['_id']}:{str(code).strip()}", environ)
    if expected is None or not hmac.compare_digest(expected, held["code_hash"]):
        return False
    db[LOGIN_CODES].delete_one({"_id": user_doc["_id"]})
    return True


# --- admin case notices -----------------------------------------------------

def notify_case_admin(db, user_doc, case, type_label, environ=None, now=None):
    """Text one opted-in admin that a case waits. No personal data in the text."""
    if not is_enabled(environ) or user_doc.get("sms_case_notices") is not True:
        return None
    number = case.get("running_num")
    text = f"Mielenosoitukset.fi: uusi tapaus #{number} ({type_label}) odottaa. {CASE_URL.format(case['_id'])}"
    return enqueue(db, user_doc, CASE_NOTICE, text, f"{case['_id']}:{user_doc['_id']}", environ=environ, now=now)
