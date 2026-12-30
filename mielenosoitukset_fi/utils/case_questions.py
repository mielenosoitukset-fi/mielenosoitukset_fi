"""Questions from case handlers to the person who submitted a demonstration (issue #976).

A handler asks a question inside a ``new_demo`` case. The question is mailed to the
submitter together with a private link to a reply page. Everything is stored on the
same case, in two collections:

* ``case_questions``: one document per message, ``direction`` ``out`` (handler to
  submitter) or ``in`` (the submitter's answer). Outgoing documents keep author,
  recipient, full text, time and queue outcome.
* ``case_answer_links``: the credential of the reply page. Only a SHA-256 hash of
  the token is stored; the raw token exists in the mail (and so in the mail queue until it is purged) and nowhere else. A link is valid for
  ``LINK_DAYS`` days, can be revoked and is replaced (the old one revoked) each
  time a new question is mailed. It is bound to one case and this one purpose, so it
  is never a demonstration edit, approval or cancellation token.

The reply page shows the user-visible messages of this case, the demonstration's
title, date and city and a plain status. It never shows internal notes, audit data,
other people's details or admin links.

Awaiting information is recorded in ``cases.meta.info_state`` (``awaiting`` after a
question, ``answered`` after an answer). It changes nothing else: the city review
deadline keeps running and is neither reset nor extended by a question.

On by default (Olivia asked for this mail, 29 Nov): ``CASE_QUESTIONS_ENABLED`` switches it
off when set to 0/false/no/off in the Flask environment.

The link ends when the case is closed. A reporter who lost an expired or replaced link asks
for a new one on the page; it goes to the address the case already holds.
"""
import hashlib
import os
import re
import secrets
import unicodedata
from datetime import timedelta

from bson import ObjectId

from mielenosoitukset_fi.emailer.environment import email_subject
from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.time_utils import utcnow

ENV_FLAG = "CASE_QUESTIONS_ENABLED"
OFF_VALUES = {"0", "false", "no", "off"}
RESEND_INTERVAL = timedelta(hours=1)
# Every case type with someone to write to, except support tickets (they have their own mail reply).
EXCLUDED_TYPES = frozenset({"support_ticket"})
TYPE_LABELS = {
    "new_demo": "Mielenosoituksen ilmoitus",
    "demo_error_report": "Virheilmoitus",
    "demo_edit_suggestion": "Muutosehdotus",
    "organization_edit_suggestion": "Organisaation muutospyyntö",
    "demo_cancellation_request": "Peruutuspyyntö",
    "demo_cancelled": "Peruttu mielenosoitus",
    "city_admin_application": "Kaupunkiadminhakemus",
    "account_deletion_request": "Tilin poistopyyntö",
    "organization_right_request": "Hyväksymisoikeuspyyntö",
}
PURPOSE = "case_answer"
LINK_DAYS = 30
MAX_BODY = 2000
SITE_URL = "https://mielenosoitukset.fi"
PAGE_PATH = "/vastaa#"  # the token rides in the URL fragment: browsers never send it to servers, logs or referrers
EMAIL_TEMPLATE = "customer_support/case_question.html"
LINK_TEMPLATE = "customer_support/case_link.html"
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
# An identical message to the same case within this window is a retry, not a new message.
DUPLICATE_WINDOW = timedelta(minutes=5)
# Abuse limits: handlers per case, reporter answers per case, mail to handlers per case.
MAX_HANDLER_MESSAGES_PER_DAY = 5
MAX_ANSWERS = 20
ANSWER_MAIL_INTERVAL = timedelta(hours=1)


class QuestionError(Exception):
    """A request that cannot be done; ``code`` picks the message and status."""

    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


def is_enabled(environ=None):
    environ = os.environ if environ is None else environ
    return str(environ.get(ENV_FLAG, "")).strip().lower() not in OFF_VALUES


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def clean_body(value):
    """Plain text only: no control characters, bounded length, never empty."""
    text = value if isinstance(value, str) else ""
    # Drop control, format (bidi override, zero width) and line/paragraph separator characters.
    text = "".join(ch for ch in text.replace("\r\n", "\n").replace("\r", "\n")
                   if ch == "\n" or unicodedata.category(ch) not in {"Cc", "Cf", "Zl", "Zp"})
    text = text.strip()
    if not text:
        raise QuestionError("empty")
    if len(text) > MAX_BODY:
        raise QuestionError("too_long")
    return text


def _valid(value):
    value = value.strip() if isinstance(value, str) else ""
    return value if EMAIL_PATTERN.match(value) else ""


def submitter_email(db, case):
    """Where the reporter of this case can be reached, from what the case type stored.

    The submitter record of a new demonstration, the contact on the case, the reporter of an
    error report or suggestion, and last the e-mail of the signed-in account that opened it.
    """
    candidates = []
    demo_id = case.get("demo_id")
    if case.get("type") == "new_demo" and demo_id and ObjectId.is_valid(str(demo_id)):
        record = db.submitters.find_one({"demonstration_id": ObjectId(str(demo_id))}, {"submitter_email": 1})
        candidates.append((record or {}).get("submitter_email"))
    submitter = case.get("submitter") or {}
    meta = case.get("meta") or {}
    candidates += [submitter.get("submitter_email"), submitter.get("email"), meta.get("reporter_email"),
                   meta.get("requester_email"), (case.get("error_report") or {}).get("reporter_email")]
    if case.get("type") == "demo_edit_suggestion":
        suggestion = db.demo_suggestions.find_one({"_id": case["_id"]}, {"reporter_email": 1})
        candidates.append((suggestion or {}).get("reporter_email"))
    for value in candidates:
        if _valid(value):
            return _valid(value)
    owner = case.get("submitter_id")
    if owner and ObjectId.is_valid(str(owner)):
        account = db.users.find_one({"_id": ObjectId(str(owner))}, {"email": 1})
        return _valid((account or {}).get("email"))
    return ""


def can_ask(case):
    return (bool(case) and case.get("type") in TYPE_LABELS and case.get("type") not in EXCLUDED_TYPES
            and not (case.get("meta") or {}).get("closed"))


def _active_link_filter(now):
    return {"purpose": PURPOSE, "revoked_at": None, "expires_at": {"$gt": now}}


def revoke_links(db, case_id, reason, now=None):
    now = now or utcnow()
    result = db.case_answer_links.update_many(
        {"case_id": case_id, "purpose": PURPOSE, "revoked_at": None},
        {"$set": {"revoked_at": now, "revoked_reason": reason}},
    )
    return result.modified_count


def issue_link(db, case, created_by, now=None):
    """Create the case's new link; returns (raw token, link id). The old link stays valid
    until the mail with the new one is queued (``ask`` revokes it then)."""
    now = now or utcnow()
    token = secrets.token_urlsafe(32)
    link_id = db.case_answer_links.insert_one({
        "case_id": case["_id"], "purpose": PURPOSE, "token_hash": hash_token(token),
        "created_at": now, "created_by": created_by, "expires_at": now + timedelta(days=LINK_DAYS),
        "revoked_at": None, "last_used_at": None,
    }).inserted_id
    return token, link_id


def active_link(db, case_id, now=None):
    now = now or utcnow()
    return db.case_answer_links.find_one({"case_id": case_id, **_active_link_filter(now)}, {"expires_at": 1, "created_at": 1})


LOCK_SECONDS = 30


def _lock_case(db, case_id, now):
    """Take a short per-case lock so two concurrent sends cannot both pass the limit checks."""
    stale = now - timedelta(seconds=LOCK_SECONDS)
    taken = db.cases.find_one_and_update(
        {"_id": case_id, "$or": [{"meta.link_lock": {"$exists": False}}, {"meta.link_lock": None}, {"meta.link_lock": {"$lt": stale}}]},
        {"$set": {"meta.link_lock": now}}, projection={"_id": 1})
    if not taken:
        raise QuestionError("busy", 429)


def _unlock_case(db, case_id):
    try:
        db.cases.update_one({"_id": case_id}, {"$unset": {"meta.link_lock": ""}})
    except Exception:
        logger.exception("Could not release the send lock on case %s", case_id)


def ask(db, case, author, body, email_sender, now=None):
    now = now or utcnow()
    if not can_ask(case):
        raise QuestionError("not_available", 409)
    _lock_case(db, case["_id"], now)
    try:
        return _ask_locked(db, case, author, body, email_sender, now)
    finally:
        _unlock_case(db, case["_id"])


def _ask_locked(db, case, author, body, email_sender, now):
    """Mail ``body`` to the submitter of ``case`` and record it. ``author`` is the signed-in admin.

    Returns the stored question. Raises ``QuestionError`` before anything is sent when
    the case cannot take a question; mail that cannot be queued leaves no usable link.
    """
    text = clean_body(body)
    recipient = submitter_email(db, case)
    if not recipient:
        raise QuestionError("no_recipient", 409)
    if db.case_questions.find_one({"case_id": case["_id"], "direction": "out", "body": text,
                                   "created_at": {"$gte": now - DUPLICATE_WINDOW}}, {"_id": 1}):
        raise QuestionError("duplicate", 409)

    if db.case_questions.count_documents({"case_id": case["_id"], "direction": "out",
                                          "created_at": {"$gte": now - timedelta(days=1)}}) >= MAX_HANDLER_MESSAGES_PER_DAY:
        raise QuestionError("rate_limited", 429)
    token, link_id = issue_link(db, case, author["id"], now)
    question_id = ObjectId()
    try:
        queue_id = email_sender.queue_email(
            template_name=EMAIL_TEMPLATE,
            subject=email_subject("Viesti ilmoituksestasi (#%(running_num)s)", running_num=case.get("running_num")),
            recipients=[recipient],
            context={"question": text, "demo_title": _demo_title(db, case) or TYPE_LABELS.get(case.get("type"), ""), "page_url": f"{SITE_URL}{PAGE_PATH}{token}",
                     "valid_days": LINK_DAYS, "running_num": case.get("running_num")},
            require_acknowledged=True,
        )
        if queue_id is None:
            raise RuntimeError("Email queue receipt is missing")
    except Exception:
        # The mail never left: the new link must not stay usable; the earlier one is untouched.
        db.case_answer_links.update_one({"_id": link_id}, {"$set": {"revoked_at": now, "revoked_reason": "queue_failed"}})
        logger.exception("Could not queue the question for case %s", case.get("_id"))
        raise QuestionError("queue_failed", 502)

    db.case_answer_links.update_many({"case_id": case["_id"], "purpose": PURPOSE, "revoked_at": None, "_id": {"$ne": link_id}},
                                     {"$set": {"revoked_at": now, "revoked_reason": "rotated"}})
    question = {
        "_id": question_id, "case_id": case["_id"], "demo_id": case.get("demo_id"), "direction": "out",
        "author_id": author["id"], "author_label": author["label"], "recipient_email": recipient,
        "body": text, "created_at": now, "queue": {"state": "queued", "queue_id": queue_id},
    }
    db.case_questions.insert_one(question)
    db.cases.update_one({"_id": case["_id"]}, {
        "$set": {"meta.info_state": "awaiting", "meta.info_question_id": question_id,
                 "meta.info_asked_at": now, "updated_at": now},
        "$push": {"case_history": {
            "timestamp": now, "action": "Viesti lisätty ilmoittajalle lähetettävien jonoon.",
            "user": author["label"], "mech_action": "ask_submitter",
            "metadata": {"question_id": str(question_id), "queue_id": str(queue_id)},
        }},
    })
    return question


def _demo_title(db, case):
    demo_id = case.get("demo_id")
    if demo_id and ObjectId.is_valid(str(demo_id)):
        demo = db.demonstrations.find_one({"_id": ObjectId(str(demo_id))}, {"title": 1}) or {}
        return demo.get("title") or ""
    return ""


def revoke(db, case, author, now=None):
    """Handler ends the submitter's access; the answer page stops working at once."""
    now = now or utcnow()
    count = revoke_links(db, case["_id"], "revoked", now)
    if count:
        db.cases.update_one({"_id": case["_id"]}, {"$push": {"case_history": {
            "timestamp": now, "action": "Ilmoittajan vastauslinkki peruttu.", "user": author["label"],
            "mech_action": "revoke_answer_link", "metadata": {},
        }}, "$set": {"updated_at": now}})
    return count


def resend_link(db, token, email_sender, now=None):
    """Mail a fresh link to the address the case already holds, for a reporter who still has
    an expired or replaced link. A link a handler revoked cannot be renewed this way, and a
    closed case has no link at all. At most one new link an hour per case."""
    now = now or utcnow()
    if not isinstance(token, str) or not TOKEN_PATTERN.match(token):
        raise QuestionError("invalid", 404)
    link = db.case_answer_links.find_one({"token_hash": hash_token(token), "purpose": PURPOSE})
    if not link:
        raise QuestionError("invalid", 404)
    if link.get("revoked_at") and link.get("revoked_reason") != "rotated":
        raise QuestionError("revoked", 410)
    case = db.cases.find_one({"_id": link["case_id"], "type": {"$in": sorted(set(TYPE_LABELS) - EXCLUDED_TYPES)}})
    if not case:
        raise QuestionError("invalid", 404)
    _lock_case(db, case["_id"], now)
    try:
        case = db.cases.find_one({"_id": case["_id"]}) or case
        _resend_locked(db, link, case, email_sender, now)
    finally:
        _unlock_case(db, case["_id"])
    return True


def _resend_locked(db, link, case, email_sender, now):
    if (case.get("meta") or {}).get("closed"):
        raise QuestionError("closed", 410)
    last = (case.get("meta") or {}).get("link_resent_at")
    if last and last > now - RESEND_INTERVAL:
        raise QuestionError("wait", 429)
    recipient = submitter_email(db, case)
    if not recipient:
        raise QuestionError("no_recipient", 409)
    new_token, link_id = issue_link(db, case, "recovery", now)
    try:
        queue_id = email_sender.queue_email(
            template_name=LINK_TEMPLATE,
            subject=email_subject("Uusi linkki ilmoituksesi viesteihin (#%(running_num)s)", running_num=case.get("running_num")),
            recipients=[recipient],
            context={"demo_title": _demo_title(db, case) or TYPE_LABELS.get(case.get("type"), ""), "page_url": f"{SITE_URL}{PAGE_PATH}{new_token}",
                     "valid_days": LINK_DAYS, "running_num": case.get("running_num")},
            require_acknowledged=True,
        )
        if queue_id is None:
            raise RuntimeError("Email queue receipt is missing")
    except Exception:
        db.case_answer_links.update_one({"_id": link_id}, {"$set": {"revoked_at": now, "revoked_reason": "queue_failed"}})
        logger.exception("Could not queue the new link for case %s", case.get("_id"))
        raise QuestionError("queue_failed", 502)
    db.case_answer_links.update_many({"case_id": case["_id"], "purpose": PURPOSE, "revoked_at": None, "_id": {"$ne": link_id}},
                                     {"$set": {"revoked_at": now, "revoked_reason": "rotated"}})
    db.cases.update_one({"_id": case["_id"]}, {
        "$set": {"meta.link_resent_at": now, "updated_at": now},
        "$push": {"case_history": {
            "timestamp": now, "action": "Ilmoittaja pyysi uuden vastauslinkin; se lähetettiin tapaukseen tallennettuun osoitteeseen.",
            "user": "Ilmoittaja", "mech_action": "resend_answer_link", "metadata": {"queue_id": str(queue_id)},
        }},
    })


# --- the submitter's side -------------------------------------------------------------


def resolve(db, token, now=None, touch=False):
    """The link document and its case, or ``QuestionError`` ``invalid``/``revoked``/``expired``.

    A token of the wrong shape, an unknown one and one for another purpose all answer
    ``invalid``, so nothing about which cases exist leaks.
    """
    now = now or utcnow()
    if not isinstance(token, str) or not TOKEN_PATTERN.match(token):
        raise QuestionError("invalid", 404)
    link = db.case_answer_links.find_one({"token_hash": hash_token(token), "purpose": PURPOSE})
    if not link:
        raise QuestionError("invalid", 404)
    if link.get("revoked_at"):
        raise QuestionError("replaced" if link.get("revoked_reason") == "rotated" else "revoked", 410)
    if link["expires_at"] <= now:
        raise QuestionError("expired", 410)
    case = db.cases.find_one({"_id": link["case_id"], "type": {"$in": sorted(set(TYPE_LABELS) - EXCLUDED_TYPES)}})
    if not case:
        raise QuestionError("invalid", 404)
    if (case.get("meta") or {}).get("closed"):
        # The link ends with the case: nothing more to read or answer.
        raise QuestionError("closed", 410)
    if touch:
        db.case_answer_links.update_one({"_id": link["_id"]}, {"$set": {"last_used_at": now}})
    return link, case


def public_status(db, case):
    """A plain status key for the submitter: no moderation detail."""
    meta = case.get("meta") or {}
    demo = None
    if case.get("demo_id") and ObjectId.is_valid(str(case["demo_id"])):
        demo = db.demonstrations.find_one({"_id": ObjectId(str(case["demo_id"]))},
                                          {"approved": 1, "accepted": 1, "rejected": 1, "cancelled": 1, "title": 1, "date": 1, "city": 1})
    demo = demo or {}
    # Only a new demonstration's own decision is shown; other reports say just open or closed.
    own = case.get("type") == "new_demo"
    if own and demo.get("cancelled"):
        status = "cancelled"
    elif own and (demo.get("approved") or demo.get("accepted")):
        status = "approved"
    elif own and demo.get("rejected"):
        status = "rejected"
    elif meta.get("closed"):
        status = "closed"
    elif meta.get("info_state") == "awaiting":
        status = "awaiting_answer"
    else:
        status = "in_review"
    return status, demo


def public_view(db, link, case):
    status, demo = public_status(db, case)
    newest = list(db.case_questions.find({"case_id": case["_id"]}).sort([("created_at", -1), ("_id", -1)]).limit(200))
    messages = [{"direction": doc["direction"], "body": doc["body"], "created_at": doc["created_at"]} for doc in reversed(newest)]
    return {
        "status": status,
        "demo": {"title": demo.get("title") or TYPE_LABELS.get(case.get("type"), ""), "date": str(demo.get("date") or ""), "city": demo.get("city") or ""},
        "messages": messages,
        # Replying is allowed while a question is open or after the case has been answered once;
        # never after the case is closed or the demonstration decided.
        "can_reply": status in {"awaiting_answer", "in_review"} and any(m["direction"] == "out" for m in messages),
        "expires_at": link["expires_at"],
    }


def answer(db, token, body, request_id, now=None):
    """Store the submitter's answer. Retries (same ``request_id`` or same text) store nothing twice."""
    now = now or utcnow()
    link, case = resolve(db, token, now, touch=True)
    text = clean_body(body)
    request_id = request_id if isinstance(request_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", request_id) else None
    status, _demo = public_status(db, case)
    if status not in {"awaiting_answer", "in_review"} or not db.case_questions.find_one({"case_id": case["_id"], "direction": "out"}, {"_id": 1}):
        raise QuestionError("closed", 409)
    earlier = None
    if request_id:
        earlier = db.case_questions.find_one({"case_id": case["_id"], "direction": "in", "request_id": request_id}, {"_id": 1})
    if not earlier:
        earlier = db.case_questions.find_one({"case_id": case["_id"], "direction": "in", "body": text,
                                              "created_at": {"$gte": now - DUPLICATE_WINDOW}}, {"_id": 1})
    if earlier:
        return {"stored": False, "case": case, "mail": False}
    if db.case_questions.count_documents({"case_id": case["_id"], "direction": "in"}) >= MAX_ANSWERS:
        raise QuestionError("limit", 429)
    last_mail = (case.get("meta") or {}).get("info_notice_mailed_at")
    mail = not last_mail or last_mail <= now - ANSWER_MAIL_INTERVAL
    db.case_questions.insert_one({
        "case_id": case["_id"], "demo_id": case.get("demo_id"), "direction": "in", "link_id": link["_id"],
        "body": text, "created_at": now, "request_id": request_id,
    })
    db.cases.update_one({"_id": case["_id"]}, {
        "$set": {"meta.info_state": "answered", "meta.info_answered_at": now, "updated_at": now,
                 **({"meta.info_notice_mailed_at": now} if mail else {})},
        "$push": {"case_history": {
            "timestamp": now, "action": "Ilmoittaja vastasi kysymykseen.", "user": None,
            "mech_action": "submitter_answered", "metadata": {"link_id": str(link["_id"])},
        }},
    })
    return {"stored": True, "case": db.cases.find_one({"_id": case["_id"]}), "mail": mail}
