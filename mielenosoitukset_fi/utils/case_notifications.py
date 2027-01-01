"""Site inbox notices for new admin cases.

Every admin who may view a new case gets one notice in the site inbox (the bell),
with a direct link to the case. Who may view a case is decided by the same
``case_scope_query`` the case pages use, so a city admin hears only about
cases from their own cities. With ``CASE_NOTIFICATION_EMAILS_ENABLED`` they also
get one e-mail each (queued, one recipient per mail, sent only when the inbox
notice is first created). Maintainer decision 20 Nov 2026: admins with
case rights everywhere (full admins and global case grants) always get the
mail; admins with only city-scoped case rights get it when they opt in on the
case list (``users.case_notice_emails``). Each case records who was notified
and who was mailed (``notified_users``) and shows it on the case page. The
shared support inbox keeps its existing mails. For new demonstrations the
personal moderation mail also serves as the case email for its recipients.

Delivery runs as a background job so it covers every place that opens a case
(Flask routes, scripts, the Go API) and retries after a failure. A stable
notice ID keeps reruns from duplicating notices or marking a read one unread.
The notice stores only the case number, type and linked demonstration title,
never submitter details. The inbox rechecks access and hides the notice once
the case is closed or the admin loses access.

Both switches are on by default (maintainer go, 20 Nov 2026). Setting
``CASE_NOTIFICATIONS_ENABLED`` or ``CASE_NOTIFICATION_EMAILS_ENABLED`` to
``0``/``false``/``no``/``off`` in the Flask environment switches that part off.
"""
import os
from datetime import timedelta, timezone

from bson import ObjectId

from mielenosoitukset_fi.utils import admin_alerts, moderation_mail
from mielenosoitukset_fi.utils.scope_grants import live_grant_filter
from mielenosoitukset_fi.utils.case_access import case_scope_query, global_case_permission
from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.system_teams import SUPER_ROLES, active_account
from mielenosoitukset_fi.utils.time_utils import utcnow
from mielenosoitukset_fi.emailer.environment import email_subject

ENV_FLAG = "CASE_NOTIFICATIONS_ENABLED"
EMAIL_ENV_FLAG = "CASE_NOTIFICATION_EMAILS_ENABLED"
SITE_URL = "https://mielenosoitukset.fi"
EMAIL_TEMPLATE = "admin_case_notification.html"
# Plain Finnish labels: the job runs without a request locale.
TYPE_LABELS = {
    "new_demo": "Uusi mielenosoitus",
    "demo_error_report": "Virheilmoitus",
    "demo_edit_suggestion": "Muutosehdotus",
    "organization_edit_suggestion": "Organisaation muutospyyntö",
    "demo_cancellation_request": "Peruutuspyyntö",
    "demo_cancelled": "Peruttu mielenosoitus",
    "support_ticket": "Tukipyyntö",
}
NOTICE_TYPE = "new_case"
# City admin applications already notify the national team themselves.
SKIPPED_TYPES = frozenset({"city_admin_application"})
# Only fresh cases: turning the switch on must not flood inboxes with history.
LOOKBACK = timedelta(days=2)


OFF_VALUES = {"0", "false", "no", "off"}


def _flag(environ, name):
    """On by default since 20 Nov 2026; set the flag to 0/false/no/off to switch off."""
    environ = os.environ if environ is None else environ
    return str(environ.get(name, "")).strip().lower() not in OFF_VALUES


def is_enabled(environ=None):
    return _flag(environ, ENV_FLAG)


def emails_enabled(environ=None):
    return _flag(environ, EMAIL_ENV_FLAG)


_SENDER = None


def _email_sender():
    """One shared sender per process, created only when mail is switched on."""
    global _SENDER
    if _SENDER is None:
        from mielenosoitukset_fi.emailer.EmailSender import EmailSender
        _SENDER = EmailSender()
    return _SENDER


def _queue_email(sender, recipient_email, case, payload, user_id=None):
    running_num = payload.get("running_num") or ""
    type_label = TYPE_LABELS.get(case.get("type"), "Tapaus")
    sender.queue_email(
        template_name=EMAIL_TEMPLATE,
        subject=email_subject("Uusi tapaus #%(running_num)s: %(type_label)s", running_num=running_num, type_label=type_label),
        recipients=[recipient_email],
        context={
            "running_num": running_num,
            "type_label": type_label,
            "demo_title": payload.get("demo_title") or "",
            "case_link": f"{SITE_URL}/admin/case/{case['_id']}/",
        },
        track={"case_id": case["_id"], "user_id": user_id},
    )


def _candidate_users(db):
    """Accounts that could hold VIEW_CASE in some scope; filtered exactly later."""
    ids = set()
    for doc in db.users.find(
        {"$or": [
            {"global_admin": True},
            {"role": {"$in": sorted(SUPER_ROLES)}},
            {"global_permissions": "VIEW_CASE"},
        ]},
        {"_id": 1},
    ):
        ids.add(doc["_id"])
    for grant in db.admin_scope_grants.find(
        {"permissions": "VIEW_CASE", **live_grant_filter()},
        {"user_id": 1},
    ):
        if ObjectId.is_valid(str(grant.get("user_id", ""))):
            ids.add(ObjectId(str(grant["user_id"])))
    if not ids:
        return []
    return [doc for doc in db.users.find({"_id": {"$in": list(ids)}}) if active_account(doc)]


def _org_admin_candidates(db, case_id):
    """Admins and owners of the organisations a case is about."""
    from mielenosoitukset_fi.utils.case_access import ORG_ROLES

    case = db.cases.find_one({"_id": case_id}, {"demo_id": 1, "organization_id": 1}) or {}
    org_ids = set()
    if case.get("organization_id") and ObjectId.is_valid(str(case["organization_id"])):
        org_ids.add(ObjectId(str(case["organization_id"])))
    demo_id = case.get("demo_id")
    if demo_id and ObjectId.is_valid(str(demo_id)):
        demo = db.demonstrations.find_one({"_id": ObjectId(str(demo_id))}, {"organizers": 1}) or {}
        for organizer in demo.get("organizers") or []:
            org_id = organizer.get("organization_id") if isinstance(organizer, dict) else None
            if org_id and ObjectId.is_valid(str(org_id)):
                org_ids.add(ObjectId(str(org_id)))
    if not org_ids:
        return []
    forms = list(org_ids) + [str(value) for value in org_ids]
    user_ids = {
        ObjectId(str(doc["user_id"]))
        for doc in db.memberships.find(
            {"organization_id": {"$in": forms}, "role": {"$in": sorted(ORG_ROLES)}}, {"user_id": 1})
        if ObjectId.is_valid(str(doc.get("user_id", "")))
    }
    if not user_ids:
        return []
    return [doc for doc in db.users.find({"_id": {"$in": list(user_ids)}}) if active_account(doc)]


def _can_view(db, user, case_id):
    scope = case_scope_query(user, "VIEW_CASE")
    if scope is None:
        return False
    return db.cases.find_one({"$and": [scope, {"_id": case_id}]}, {"_id": 1}) is not None


def case_recipients(db, case_id, users=None):
    """Return (user document, User) pairs for active admins who may view the case."""
    from mielenosoitukset_fi.users.models import User

    recipients = []
    if users is None:
        users = _candidate_users(db)
        known = {doc["_id"] for doc in users}
        users = users + [doc for doc in _org_admin_candidates(db, case_id) if doc["_id"] not in known]
    for doc in users:
        try:
            user = User.from_db(doc)
            if _can_view(db, user, case_id):
                recipients.append((doc, user))
        except Exception:
            logger.exception("Could not check case access for user %s", doc.get("_id"))
    return recipients


def _payload(db, case):
    payload = {"case_id": case["_id"], "running_num": case.get("running_num"), "case_type": case.get("type")}
    demo_id = case.get("demo_id")
    if demo_id and ObjectId.is_valid(str(demo_id)):
        demo = db.demonstrations.find_one({"_id": ObjectId(str(demo_id))}, {"title": 1})
        if demo and demo.get("title"):
            payload["demo_title"] = demo["title"]
    return payload


def wants_email(doc, user):
    """Global case admins always get mail; city-scoped and organisation admins opt in."""
    return global_case_permission(user, "VIEW_CASE") or doc.get("case_notice_emails") is True


def notify_case(db, case, users=None, email_sender=None, wait_for_review_mail=False):
    """Upsert one inbox notice per recipient, and e-mail newly notified ones.

    Returns one ``{"user_id", "username", "emailed"}`` row per recipient. Pass
    ``email_sender`` to send e-mail; without it only inbox notices are written.
    With ``wait_for_review_mail``, an address that a queued review mail has yet
    to reach gets no case mail now; its row says ``deferred`` and a later call
    decides from the job's outcome.
    """
    recipients = case_recipients(db, case["_id"], users=users)
    payload = _payload(db, case)
    covered, queued = set(), set()
    if email_sender is not None and case.get("type") == "new_demo" and case.get("demo_id"):
        covered = moderation_mail.initial_recipients(db, case["demo_id"])
        if wait_for_review_mail:
            queued = moderation_mail.queued_recipients(db, case["demo_id"])
    notified = []
    for doc, user in recipients:
        user_id = doc["_id"]
        result = db.notifications.update_one(
            {"_id": f"case:{case['_id']}:{user_id}"},
            {"$setOnInsert": {
                "user_id": user_id, "type": NOTICE_TYPE, "payload": payload,
                "link": f"/admin/case/{case['_id']}/",
                "created_at": utcnow(), "read": False,
            }},
            upsert=True,
        )
        # Only a new or deferred notice mails, so reruns never mail twice.
        email = (doc.get("email") or "").strip()
        notice_id = f"case:{case['_id']}:{user_id}"
        due = result.upserted_id is not None or db.notifications.find_one(
            {"_id": notice_id, "mail_deferred": True}, {"_id": 1}) is not None
        deferred = False
        if email_sender is not None and due and email and wants_email(doc, user) and email.casefold() in queued:
            db.notifications.update_one({"_id": notice_id}, {"$set": {"mail_deferred": True}})
            deferred = True
        elif email_sender is not None and due and email and wants_email(doc, user):
            try:
                if email.casefold() not in covered:
                    _queue_email(email_sender, email, case, payload, user_id=user_id)
                # As for case mail, emailed means queued, not SMTP confirmation.
                db.notifications.update_one(
                    {"_id": notice_id}, {"$set": {"emailed": True}, "$unset": {"mail_deferred": ""}})
            except Exception:
                logger.exception("Failed to queue case notice mail for case %s", case.get("_id"))
        # Bark push (opt-in, off until its own switch): once, with the new notice.
        if result.upserted_id is not None and admin_alerts.is_enabled():
            admin_alerts.push_case(db, doc, case, payload, TYPE_LABELS.get(case.get("type"), "Tapaus"))
        if result.upserted_id is not None:
            try:
                from mielenosoitukset_fi.utils import sms_gateway
                sms_gateway.notify_case_admin(
                    db, doc, case, TYPE_LABELS.get(case.get("type"), "Tapaus"))
            except Exception:
                logger.exception("Failed to queue case notice SMS for case %s", case.get("_id"))
        # Read back so a rerun after a crash still reports mail sent earlier.
        notice = db.notifications.find_one({"_id": f"case:{case['_id']}:{user_id}"}, {"emailed": 1, "barked_at": 1}) or {}
        emailed = bool(notice.get("emailed"))
        notified.append({"user_id": user_id, "username": doc.get("username") or "", "emailed": emailed,
                         "bark": bool(notice.get("barked_at")),
                         **({"deferred": True} if deferred else {})})
    return notified


ANSWER_NOTICE_TYPE = "case_answer"
ANSWER_EMAIL_TEMPLATE = "admin_case_answer.html"


def notify_answer(db, case, email_sender=None, now=None):
    """Tell the current handlers that the submitter answered a question (issue #976).

    Same recipients as a new case (``case_recipients``: only accounts that may view the
    case now), but the notice is reset to unread by every answer. Mail follows the
    ``wants_email`` rule and carries no answer text; the answer is read in the case.
    Returns the number of notified accounts.
    """
    now = now or utcnow()
    payload = _payload(db, case)
    count = 0
    for doc, user in case_recipients(db, case["_id"]):
        # Only those who can read the answer hear about it (not organisation admins with view-only rights).
        scope = case_scope_query(user, "EDIT_CASE")
        if scope is None or db.cases.find_one({"$and": [scope, {"_id": case["_id"]}]}, {"_id": 1}) is None:
            continue
        notice_id = f"answer:{case['_id']}:{doc['_id']}"
        db.notifications.update_one({"_id": notice_id}, {"$set": {
            "user_id": doc["_id"], "type": ANSWER_NOTICE_TYPE, "payload": payload,
            "link": f"/admin/case/{case['_id']}/", "created_at": now, "read": False,
        }}, upsert=True)
        count += 1
        email = (doc.get("email") or "").strip()
        if email_sender is not None and email and wants_email(doc, user):
            try:
                email_sender.queue_email(
                    template_name=ANSWER_EMAIL_TEMPLATE,
                    subject=email_subject("Ilmoittaja vastasi tapauksessa #%(running_num)s", running_num=payload.get("running_num") or ""),
                    recipients=[email],
                    context={"running_num": payload.get("running_num") or "", "demo_title": payload.get("demo_title") or "",
                             "case_link": f"{SITE_URL}/admin/case/{case['_id']}/"},
                    track={"case_id": case["_id"], "user_id": doc["_id"]},
                )
            except Exception:
                logger.exception("Failed to queue answer notice mail for case %s", case.get("_id"))
    return count


# Longest a case mail waits for the review mail.
MODERATION_MAIL_WAIT = timedelta(hours=1)


def _recent(case, now, age):
    created = case.get("created_at")
    if created is None:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now - created < age


def deliver_pending(db, now=None, limit=100, email_sender=None):
    """Notify about open cases created recently that have not been notified yet."""
    now = now or utcnow()
    query = {
        "created_at": {"$gte": now - LOOKBACK},
        "type": {"$nin": sorted(SKIPPED_TYPES)},
        "meta.closed": {"$ne": True},
        "notified_at": {"$exists": False},
    }
    cases = list(db.cases.find(query).sort("created_at", 1).limit(limit))
    if not cases:
        return 0
    users = _candidate_users(db)
    delivered = 0
    for case in cases:
        try:
            # Go creates the case before preparing its recipient-specific jobs.
            # Leave it unclaimed for the next pass while preparation is active.
            if (email_sender is not None and case.get("type") == "new_demo" and case.get("demo_id")
                    and moderation_mail.preparing_submission(db, case["demo_id"])):
                continue
            known = {doc["_id"] for doc in users}
            case_users = users + [doc for doc in _org_admin_candidates(db, case["_id"]) if doc["_id"] not in known]
            notified = notify_case(db, case, users=case_users, email_sender=email_sender,
                                   wait_for_review_mail=_recent(case, now, MODERATION_MAIL_WAIT))
        except Exception:
            logger.exception("Failed to notify admins about case %s", case.get("_id"))
            continue
        if any(row.get("deferred") for row in notified):
            continue  # stays unclaimed, so a later pass settles the mail
        db.cases.update_one({"_id": case["_id"]}, {"$set": {
            "notified_at": utcnow(), "notified_count": len(notified), "notified_users": notified,
        }})
        delivered += 1
    return delivered


def notice_visible(db, doc, user_id, user_cache):
    """Inbox read check: the case is still open and the reader may still view it.

    The reader's case scope is resolved once per inbox read (``user_cache``),
    not once per notice, because the inbox is read on every page render.
    """
    from mielenosoitukset_fi.users.models import User

    case_id = (doc.get("payload") or {}).get("case_id")
    if case_id is None:
        return False
    if "scope" not in user_cache:
        user_doc = db.users.find_one({"_id": ObjectId(user_id)})
        user = User.from_db(user_doc) if user_doc and active_account(user_doc) else None
        user_cache["scope"] = case_scope_query(user, "VIEW_CASE") if user else None
    scope = user_cache["scope"]
    if scope is None:
        return False
    query = {"$and": [scope, {"_id": case_id, "meta.closed": {"$ne": True}}]}
    return db.cases.find_one(query, {"_id": 1}) is not None
