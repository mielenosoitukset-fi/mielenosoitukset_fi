"""SMS login code exceptions: Hallinto's side (decision Olivia, 29 Nov 2026).

SMS costs money, so no account gets login codes by SMS on its own. A code may be
sent only while ``users.sms_login_exception`` is live, and that record is written
only here, by a Hallinto decision (an asia with a verified decision, for a
special reason). Admins and ordinary users are treated alike; ``god`` never
gets one. Hallinto step-up never accepts SMS. See ``docs/sms-login-exception-contract.md``.

Trust model as in ``org_rights``: the caller has already verified the mTLS
workload identity, the action-bound proof (fresh MFA) and Hallinto's attestation
for the exact intent. Flask re-checks every rule itself; an attestation never
overrides one. Every refusal to write is the same ``unsupported_scope``, except
that nobody grants or ends their own exception (``denied``). Writes go through
the audited client, the operation journal (account key ``sms-exception:<account id>``)
and the account's own exception history.

The record::

    {grant_id, decision_id, decision_revision, reason, granted_at, granted_by,
     valid_until, status, ended_at, ended_reason}

``status`` is ``live``, ``revoked`` or ``frozen``. Expiry is on read, no job.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from mielenosoitukset_fi.utils import sms_gateway
from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.system_teams import active_account
from mielenosoitukset_fi.utils.time_utils import utcnow

from . import city_grants as cg
from . import role_bundles as rb

EXCEPTION = "sms_login_code"
MAX_VALIDITY = timedelta(days=90)
GRANT_FIELDS = {"grant_id", "exception", "account_id", "decision_id", "decision_revision", "reason",
                "valid_until", "expected_state", "authority_attestation"}
END_FIELDS = {"grant_id", "exception", "kind", "account_id", "decision_id", "decision_revision",
              "authority_attestation"}
GRANT_APPROVAL_FIELDS = GRANT_FIELDS - {"expected_state", "authority_attestation"}
END_APPROVAL_FIELDS = END_FIELDS - {"authority_attestation"}
END_KINDS = {"revoke": "revoked", "freeze": "frozen"}
END_REASONS = {"revoked": "hallinto_revoked", "frozen": "hallinto_frozen"}
REASON_LIMIT = 300
HELSINKI = ZoneInfo("Europe/Helsinki")
LIVE = "live"


def is_exception_fields(fields: Any) -> bool:
    return isinstance(fields, dict) and fields.get("exception") == EXCEPTION


def field_kind(fields: dict) -> Optional[str]:
    """grant | end, from the exact field set; None when it is neither."""
    if set(fields) == GRANT_APPROVAL_FIELDS:
        return "grant"
    if set(fields) == END_APPROVAL_FIELDS:
        return "end"
    return None


# --------------------------------------------------------------------------- #
# Intents
# --------------------------------------------------------------------------- #

def _id_ok(value) -> bool:
    return isinstance(value, str) and bool(cg.ACCOUNT_ID.match(value))


def _key_ok(value) -> bool:
    return isinstance(value, str) and bool(cg.IDEMPOTENCY_KEY.match(value))


def _line_ok(value, limit=REASON_LIMIT) -> bool:
    return (isinstance(value, str) and 1 <= len(value) <= limit and value == value.strip()
            and "\n" not in value and "\r" not in value)


def _decision_ok(request: dict) -> bool:
    revision = request["decision_revision"]
    attestation = request["authority_attestation"]
    return bool(cg._non_empty_id(request["decision_id"]) and type(revision) is int and revision >= 1
                and isinstance(attestation, str) and 1 <= len(attestation) <= 16384
                and request["exception"] == EXCEPTION and _id_ok(request["account_id"])
                and _key_ok(request["grant_id"]))


def _valid_until(request: dict, now=None) -> Optional[Any]:
    end = cg.parse_valid_until(request["valid_until"])
    now = now or utcnow()
    return end if end is not None and now < end <= now + MAX_VALIDITY else None


def validate_grant(request: Any) -> Optional[dict]:
    if not isinstance(request, dict) or set(request) != GRANT_FIELDS:
        return None
    if not (_decision_ok(request) and _line_ok(request["reason"]) and cg._non_empty_id(request["expected_state"])
            and _valid_until(request) is not None):
        return None
    return {key: request[key] for key in sorted(GRANT_FIELDS - {"authority_attestation"})}


def validate_end(request: Any) -> Optional[dict]:
    if not isinstance(request, dict) or set(request) != END_FIELDS:
        return None
    if not (_decision_ok(request) and request["kind"] in END_KINDS):
        return None
    return {key: request[key] for key in sorted(END_FIELDS - {"authority_attestation"})}


def grant_digest(request: Any) -> Optional[str]:
    intent = validate_grant(request)
    return cg._digest(intent) if intent is not None else None


def end_digest(request: Any) -> Optional[str]:
    intent = validate_end(request)
    return cg._digest(intent) if intent is not None else None


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #

def record(user_doc: Optional[dict]) -> Optional[dict]:
    row = (user_doc or {}).get("sms_login_exception")
    return row if isinstance(row, dict) else None


def status_of(user_doc: Optional[dict], now=None) -> str:
    """live | expired | revoked | frozen | none."""
    row = record(user_doc)
    if row is None:
        return "none"
    if row.get("status") == LIVE:
        until = row.get("valid_until")
        return LIVE if until and until > (now or utcnow()) else "expired"
    return row.get("status") if row.get("status") in END_REASONS.values() or row.get("status") in END_KINDS.values() else "revoked"


def expected_state(user_doc: dict) -> str:
    row = record(user_doc) or {}
    phone = user_doc.get("phone") or {}
    return cg._digest({
        "account": str(user_doc["_id"]), "role": user_doc.get("role"),
        "active": active_account(user_doc),
        "phone_verified": bool(sms_gateway.verified_number(user_doc)),
        "phone_verified_at": phone.get("verified_at"),
        "exception": {"grant_id": row.get("grant_id"), "status": status_of(user_doc)},
    })


def _month_start(now) -> datetime:
    local = now.replace(tzinfo=timezone.utc).astimezone(HELSINKI)
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def _iso(value) -> Optional[str]:
    return value.strftime(cg.INSTANT) if value else None


def read_state(db, account_id: str, now=None) -> Optional[dict]:
    """The state read of one account, with this month's SMS count; None when it does not exist."""
    if not _id_ok(account_id):
        return None
    doc = db.users.find_one({"_id": ObjectId(account_id)})
    if doc is None:
        return None
    now = now or utcnow()
    row = record(doc) or {}
    since = _month_start(now)
    return {
        "account_id": account_id, "exception": EXCEPTION, "status": status_of(doc, now),
        "grant_id": row.get("grant_id"), "decision_id": row.get("decision_id"),
        "valid_until": _iso(row.get("valid_until")), "ended_at": _iso(row.get("ended_at")),
        "ended_reason": row.get("ended_reason"),
        "has_verified_number": bool(sms_gateway.verified_number(doc)),
        "sms_this_month": db[sms_gateway.OUTBOX].count_documents(
            {"user_id": doc["_id"], "purpose": sms_gateway.LOGIN_CODE, "created_at": {"$gte": since}}),
        "sms_all_accounts_this_month": db[sms_gateway.OUTBOX].count_documents(
            {"purpose": sms_gateway.LOGIN_CODE, "created_at": {"$gte": since}}),
    }


def approval_state(db, fields: dict) -> Optional[dict]:
    """For the approval page: who and what is being decided, the state to sign and whether it may go ahead."""
    kind = field_kind(fields)
    if kind is None or not _id_ok(fields["account_id"]):
        return None
    doc = db.users.find_one({"_id": ObjectId(fields["account_id"])})
    if doc is None:
        return None
    state = {"kind": kind, "account_name": doc.get("displayname") or doc.get("username") or "?",
             "role": doc.get("role") or "user", "eligible": True, "expected_state": expected_state(doc)}
    if kind == "grant":
        state["eligible"] = _grant_refusal(doc, fields) is None
    return state


# --------------------------------------------------------------------------- #
# Mail
# --------------------------------------------------------------------------- #

_SUBJECTS = {"granted": "Sinulle on myönnetty tekstiviestikirjautumisen poikkeus",
             "revoked": "Tekstiviestikirjautumisen poikkeuksesi on peruttu",
             "frozen": "Tekstiviestikirjautumisen poikkeuksesi on jäädytetty"}


def _notify(db, operation: dict, account_doc: dict, event: str, **extra) -> None:
    """Best effort: mail failure never changes the result. Goes to the account only."""
    try:
        email = (account_doc.get("email") or "").strip()
        if not email:
            return
        rb._email_sender().queue_email(
            template_name="sms_exception_notification.html", subject=_SUBJECTS[event], recipients=[email],
            context={"event": event, "decision_id": operation["intent"]["decision_id"], **extra})
        db[cg.OPERATIONS].update_one({"_id": operation["_id"]}, {"$set": {"notified_at": utcnow()}})
    except Exception:  # noqa: BLE001
        logger.exception("sms exception operation=%s notification failed", operation.get("_id"))


# --------------------------------------------------------------------------- #
# Journal and fence
# --------------------------------------------------------------------------- #

def _fence_key(intent: dict) -> str:
    return f"sms-exception:{intent['account_id']}"


def _precheck(db, integration, idempotency_key, intent, actor_id):
    if not isinstance(integration, str) or not integration:
        return None, cg._error("denied")
    if intent is None or not _key_ok(idempotency_key):
        return None, cg._error("unsupported_scope")
    actor = cg._actor_authorized(db, actor_id)
    if actor is None:
        return None, cg._error("denied")
    if str(actor._id) == intent["account_id"]:
        return None, cg._error("denied")  # nobody grants or ends their own
    return actor, None


def _new_operation(db, actor, integration, idempotency_key, intent):
    now = utcnow()
    digest = cg._digest(intent)
    operation = {
        "_id": ObjectId(), "integration": integration, "actor_id": str(actor._id),
        "idempotency_key": idempotency_key, "intent_digest": digest, "intent": intent,
        "account_id": _fence_key(intent), "status": "pending", "phase": "allocated",
        "created_at": now, "updated_at": now, "transitions": [{"status": "pending", "at": now}],
    }
    key = {"integration": integration, "actor_id": str(actor._id), "idempotency_key": idempotency_key}
    try:
        db[cg.OPERATIONS].insert_one(operation)
    except DuplicateKeyError:
        existing = db[cg.OPERATIONS].find_one(key)
        return None, (cg._replay(db, existing, digest) if existing is not None else cg._error("unavailable"))
    cg._log(operation, "pending")
    return operation, None


def _run(db, integration, actor_id, idempotency_key, intent, fenced: Callable) -> cg.Outcome:
    actor, error = _precheck(db, integration, idempotency_key, intent, actor_id)
    if error is not None:
        return error
    operation, replayed = _new_operation(db, actor, integration, idempotency_key, intent)
    if operation is None:
        return replayed
    fence_id = operation["account_id"]
    try:
        with cg.account_fence(db, fence_id) as fence:
            return fenced(db, operation, intent, actor, integration, fence_id, fence)
    except cg.CityGrantConflict:
        current = db[cg.OPERATIONS].find_one({"_id": operation["_id"]})
        if current and current["status"] == "pending" and current.get("phase") == "allocated":
            return cg._outcome_for(cg._reject(db, current, "stale_state"))
        return cg._outcome_for(current) if current else cg._error("unavailable")


def _refuse(db, operation, code="unsupported_scope") -> cg.Outcome:
    return cg._outcome_for(cg._reject(db, operation, code))


# --------------------------------------------------------------------------- #
# Grant
# --------------------------------------------------------------------------- #

def _grant_refusal(doc: dict, intent: dict) -> Optional[str]:
    """An internal reason to refuse (logged by code only), or None when the grant may go ahead."""
    if not active_account(doc):
        return "account_inactive"
    if doc.get("role") == "god":
        return "god"
    if not sms_gateway.verified_number(doc):
        return "no_verified_number"
    if status_of(doc) == LIVE:
        return "exception_already_live"
    if _valid_until(intent) is None:
        return "valid_until_out_of_range"
    return None


def apply_grant(db, *, integration: str, actor_id, idempotency_key: str, request: Any) -> cg.Outcome:
    """Give the account an SMS login exception (idempotent under the grant id)."""
    intent = validate_grant(request)
    if intent is not None and intent["grant_id"] != idempotency_key:
        intent = None
    return _run(db, integration, actor_id, idempotency_key, intent, _grant_fenced)


def _grant_fenced(db, operation, intent, actor, integration, fence_id, fence) -> cg.Outcome:
    account_id = ObjectId(intent["account_id"])
    doc = db.users.find_one({"_id": account_id})
    if doc is None:
        return _refuse(db, operation)
    if expected_state(doc) != intent["expected_state"]:
        return _refuse(db, operation, "stale_state")
    reason = _grant_refusal(doc, intent)
    if reason:
        logger.info("sms exception grant operation=%s refused (%s)", operation["_id"], reason)
        return _refuse(db, operation)

    end = cg.parse_valid_until(intent["valid_until"])
    now = utcnow()
    prior = record(doc)
    new_row = {"grant_id": intent["grant_id"], "decision_id": intent["decision_id"],
               "decision_revision": intent["decision_revision"], "reason": intent["reason"],
               "granted_at": now, "granted_by": str(actor._id), "valid_until": end, "status": LIVE,
               "ended_at": None, "ended_reason": None}

    def write(acting):
        guard: dict = {"_id": account_id, "role": {"$ne": "god"},
                       "sms_login_exception": {"$exists": False} if prior is None else prior}
        update: dict = {"$set": {"sms_login_exception": new_row}}
        if prior is not None:
            update["$push"] = {"sms_login_exception_history": prior}
        if not db.users.update_one(guard, update).matched_count:
            raise cg.CityGrantConflict("the account changed before the exception was written")

    operation, failed = rb._write(db, operation, intent, actor, integration, fence_id, fence, "sms_exception_v1", write)
    if failed is not None:
        return failed
    after = db.users.find_one({"_id": account_id}) or {}
    stored_row = record(after) or {}
    if stored_row.get("grant_id") != intent["grant_id"] or not cg.fence_held(db, fence_id, fence):
        return cg._outcome_for(cg._transition(db, operation, {"pending"}, "reconciliation_required"))
    receipt = {**cg._receipt_identity(operation), "status": "confirmed", "checked_at": now.strftime(cg.INSTANT),
               "effective": {"account_id": intent["account_id"], "exception": EXCEPTION,
                             "status": status_of(after), "valid_until": intent["valid_until"]}}
    stored = cg._transition(db, operation, {"pending"}, "confirmed", receipt)
    if stored.get("status") == "confirmed" and not stored.get("notified_at"):
        _notify(db, stored, after, "granted", valid_until=intent["valid_until"], reason=intent["reason"])
    return cg._outcome_for(stored)


# --------------------------------------------------------------------------- #
# End
# --------------------------------------------------------------------------- #

def apply_end(db, *, integration: str, actor_id, idempotency_key: str, request: Any) -> cg.Outcome:
    """Revoke or freeze the exception. Ends at once; idempotent; a newer grant is never touched."""
    return _run(db, integration, actor_id, idempotency_key, validate_end(request), _end_fenced)


def _end_fenced(db, operation, intent, actor, integration, fence_id, fence) -> cg.Outcome:
    account_id = ObjectId(intent["account_id"])
    doc = db.users.find_one({"_id": account_id})
    if doc is None:
        return _refuse(db, operation)
    row = record(doc) or {}
    older = [r for r in (doc.get("sms_login_exception_history") or []) if r.get("grant_id") == intent["grant_id"]]
    if row.get("grant_id") != intent["grant_id"]:
        if not older:
            return _refuse(db, operation)
        # A grant that a newer one replaced: nothing of it is left to end.
        receipt = {**cg._receipt_identity(operation), "status": "confirmed",
                   "checked_at": utcnow().strftime(cg.INSTANT),
                   "effective": {"account_id": intent["account_id"], "exception": EXCEPTION,
                                 "status": older[-1].get("status") if older[-1].get("status") != LIVE else "revoked"}}
        return cg._outcome_for(cg._transition(db, operation, {"pending"}, "confirmed", receipt))
    was_live = row.get("status") == LIVE
    now = utcnow()
    new_status = END_KINDS[intent["kind"]]

    def write(acting):
        if was_live:
            db.users.update_one(
                {"_id": account_id, "sms_login_exception.grant_id": intent["grant_id"],
                 "sms_login_exception.status": LIVE},
                {"$set": {"sms_login_exception.status": new_status, "sms_login_exception.ended_at": now,
                          "sms_login_exception.ended_reason": END_REASONS[new_status]}})

    operation, failed = rb._write(db, operation, intent, actor, integration, fence_id, fence, "sms_exception_end_v1", write)
    if failed is not None:
        return failed
    after = db.users.find_one({"_id": account_id}) or {}
    if (record(after) or {}).get("status") == LIVE or not cg.fence_held(db, fence_id, fence):
        return cg._outcome_for(cg._transition(db, operation, {"pending"}, "reconciliation_required"))
    receipt = {**cg._receipt_identity(operation), "status": "confirmed", "checked_at": now.strftime(cg.INSTANT),
               "effective": {"account_id": intent["account_id"], "exception": EXCEPTION,
                             "status": status_of(after)}}
    stored = cg._transition(db, operation, {"pending"}, "confirmed", receipt)
    if was_live and stored.get("status") == "confirmed" and not stored.get("notified_at"):
        _notify(db, stored, after, new_status)
    return cg._outcome_for(stored)
