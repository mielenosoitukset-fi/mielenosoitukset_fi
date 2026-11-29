"""Questions from case handlers to the person who submitted a demonstration (issue #976).

A handler asks a question inside a ``new_demo`` case. The question is mailed to the
submitter together with a private link to a reply page. Everything is stored on the
same case, in two collections:

* ``case_questions``: one document per message, ``direction`` ``out`` (handler to
  submitter) or ``in`` (the submitter's answer). Outgoing documents keep author,
  recipient, full text, time and queue outcome.
* ``case_answer_links``: the credential of the reply page. Only a SHA-256 hash of
  the token is stored; the raw token exists in the mail alone. A link is valid for
  ``LINK_DAYS`` days, can be revoked and is replaced (the old one revoked) each
  time a new question is mailed. It is bound to one case and this one purpose, so it
  is never a demonstration edit, approval or cancellation token.

The reply page shows the user-visible messages of this case, the demonstration's
title, date and city and a plain status. It never shows internal notes, audit data,
other people's details or admin links.

Awaiting information is recorded in ``cases.meta.info_state`` (``awaiting`` after a
question, ``answered`` after an answer). It changes nothing else: the city review
deadline keeps running and is neither reset nor extended by a question.

Off by default: ``CASE_QUESTIONS_ENABLED`` must be set to 1/true/yes/on in the Flask
environment, because the question mail is a new kind of mail to real people.
"""
import hashlib
import os
import re
import secrets
from datetime import timedelta

from bson import ObjectId

from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.time_utils import utcnow

ENV_FLAG = "CASE_QUESTIONS_ENABLED"
ON_VALUES = {"1", "true", "yes", "on"}
CASE_TYPE = "new_demo"
PURPOSE = "case_answer"
LINK_DAYS = 30
MAX_BODY = 2000
SITE_URL = "https://mielenosoitukset.fi"
PAGE_PATH = "/vastaa/"
EMAIL_TEMPLATE = "customer_support/case_question.html"
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
# An identical message to the same case within this window is a retry, not a new message.
DUPLICATE_WINDOW = timedelta(minutes=5)


class QuestionError(Exception):
    """A request that cannot be done; ``code`` picks the message and status."""

    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


def is_enabled(environ=None):
    environ = os.environ if environ is None else environ
    return str(environ.get(ENV_FLAG, "")).strip().lower() in ON_VALUES


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def clean_body(value):
    """Plain text only: no control characters, bounded length, never empty."""
    text = value if isinstance(value, str) else ""
    text = "".join(ch for ch in text.replace("\r\n", "\n").replace("\r", "\n") if ch == "\n" or ch >= " ")
    text = text.strip()
    if not text:
        raise QuestionError("empty")
    if len(text) > MAX_BODY:
        raise QuestionError("too_long")
    return text


def submitter_email(db, case):
    """Where the submitter can be reached: the submitter record of this demonstration."""
    email = ""
    demo_id = case.get("demo_id")
    if demo_id and ObjectId.is_valid(str(demo_id)):
        record = db.submitters.find_one({"demonstration_id": ObjectId(str(demo_id))}, {"submitter_email": 1})
        email = ((record or {}).get("submitter_email") or "").strip()
    if not email:
        email = ((case.get("submitter") or {}).get("submitter_email") or "").strip()
    return email if EMAIL_PATTERN.match(email) else ""


def can_ask(case):
    return bool(case) and case.get("type") == CASE_TYPE and not (case.get("meta") or {}).get("closed")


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
    """Replace the case's link with a new one; returns the raw token (shown once, in mail)."""
    now = now or utcnow()
    revoke_links(db, case["_id"], "rotated", now)
    token = secrets.token_urlsafe(32)
    db.case_answer_links.insert_one({
        "case_id": case["_id"], "purpose": PURPOSE, "token_hash": hash_token(token),
        "created_at": now, "created_by": created_by, "expires_at": now + timedelta(days=LINK_DAYS),
        "revoked_at": None, "last_used_at": None,
    })
    return token


def active_link(db, case_id, now=None):
    now = now or utcnow()
    return db.case_answer_links.find_one({"case_id": case_id, **_active_link_filter(now)}, {"expires_at": 1, "created_at": 1})


def ask(db, case, author, body, email_sender, now=None):
    """Mail ``body`` to the submitter of ``case`` and record it. ``author`` is the signed-in admin.

    Returns the stored question. Raises ``QuestionError`` before anything is sent when
    the case cannot take a question; mail that cannot be queued leaves no usable link.
    """
    now = now or utcnow()
    if not can_ask(case):
        raise QuestionError("not_available", 409)
    text = clean_body(body)
    recipient = submitter_email(db, case)
    if not recipient:
        raise QuestionError("no_recipient", 409)
    if db.case_questions.find_one({"case_id": case["_id"], "direction": "out", "body": text,
                                   "created_at": {"$gte": now - DUPLICATE_WINDOW}}, {"_id": 1}):
        raise QuestionError("duplicate", 409)

    token = issue_link(db, case, author["id"], now)
    question_id = ObjectId()
    try:
        queue_id = email_sender.queue_email(
            template_name=EMAIL_TEMPLATE,
            subject=f"Kysymys ilmoittamastasi mielenosoituksesta (#{case.get('running_num')})",
            recipients=[recipient],
            context={"question": text, "demo_title": _demo_title(db, case), "page_url": f"{SITE_URL}{PAGE_PATH}{token}",
                     "valid_days": LINK_DAYS, "running_num": case.get("running_num")},
            require_acknowledged=True,
        )
        if queue_id is None:
            raise RuntimeError("Email queue receipt is missing")
    except Exception:
        # The mail never left: the link inside it must not stay usable.
        revoke_links(db, case["_id"], "queue_failed", now)
        logger.exception("Could not queue the question for case %s", case.get("_id"))
        raise QuestionError("queue_failed", 502)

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
            "timestamp": now, "action": "Kysymys lisätty ilmoittajalle lähetettävien jonoon.",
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
        raise QuestionError("revoked", 410)
    if link["expires_at"] <= now:
        raise QuestionError("expired", 410)
    case = db.cases.find_one({"_id": link["case_id"], "type": CASE_TYPE})
    if not case:
        raise QuestionError("invalid", 404)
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
    if demo.get("cancelled"):
        status = "cancelled"
    elif demo.get("approved") or demo.get("accepted"):
        status = "approved"
    elif demo.get("rejected"):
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
    messages = [{"direction": doc["direction"], "body": doc["body"], "created_at": doc["created_at"]}
                for doc in db.case_questions.find({"case_id": case["_id"]}).sort([("created_at", 1), ("_id", 1)]).limit(200)]
    return {
        "status": status,
        "demo": {"title": demo.get("title") or "", "date": str(demo.get("date") or ""), "city": demo.get("city") or ""},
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
        return {"stored": False, "case": case}
    db.case_questions.insert_one({
        "case_id": case["_id"], "demo_id": case.get("demo_id"), "direction": "in", "link_id": link["_id"],
        "body": text, "created_at": now, "request_id": request_id,
    })
    db.cases.update_one({"_id": case["_id"]}, {
        "$set": {"meta.info_state": "answered", "meta.info_answered_at": now, "updated_at": now},
        "$push": {"case_history": {
            "timestamp": now, "action": "Ilmoittaja vastasi kysymykseen.", "user": None,
            "mech_action": "submitter_answered", "metadata": {"link_id": str(link["_id"])},
        }},
    })
    return {"stored": True, "case": db.cases.find_one({"_id": case["_id"]})}
