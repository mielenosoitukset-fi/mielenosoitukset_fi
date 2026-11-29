"""Bark push alerts for admins about new cases.

The site inbox and e-mail (``case_notifications``) are the base channels. Bark
is an extra channel for admins who want a phone push without opening the site.
It is opt-in per admin (``users.bark_key`` plus ``users.bark_case_alerts``) and
off until ``BARK_CASE_ALERTS_ENABLED`` is set to a true value in the Flask
environment (production switch-on is a deploy decision, not a code default).

Privacy: the push goes through a push service, so it carries only the case
number, the plain case type label and a link to the case. No submitter details
and no demonstration title. Urgent case types are sent time-sensitive, the
rest as ordinary pushes. The device key is a credential: it is never logged,
never written to the audit trail and never shown again after saving.

Reliability: a push is attempted once, when the inbox notice is first created.
A failure is logged by exception type only and recorded as ``bark: false`` in
the case's ``notified_users`` row. The inbox notice and e-mail remain the
reliable record. A per-admin cap keeps a flood of cases from flooding a phone.
"""
import json
import os
import re
import urllib.request
from datetime import timedelta
from urllib.parse import urlsplit

from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.time_utils import utcnow

ENV_FLAG = "BARK_CASE_ALERTS_ENABLED"
DEFAULT_URL = "https://api.day.app"
SITE_URL = "https://mielenosoitukset.fi"
SCHEMES = ("https",)  # tests widen this for a local fake server
OFF_VALUES = {"0", "false", "no", "off"}
KEY_PATTERN = re.compile(r"[A-Za-z0-9]{10,64}")
URGENT_TYPES = frozenset({"demo_cancellation_request", "demo_error_report"})
HOURLY_CAP = 20
TIMEOUT = 8


def is_enabled(environ=None):
    environ = os.environ if environ is None else environ
    return str(environ.get(ENV_FLAG, "")).strip().lower() not in OFF_VALUES


def valid_key(value):
    return bool(KEY_PATTERN.fullmatch((value or "").strip()))


def level_for(case_type):
    return "timeSensitive" if case_type in URGENT_TYPES else "active"


def _base_url(environ):
    environ = os.environ if environ is None else environ
    base = (environ.get("BARK_URL") or environ.get("BARK_API_BASE") or DEFAULT_URL).strip().rstrip("/")
    if urlsplit(base).scheme not in SCHEMES:
        raise ValueError("BARK_URL must be https")
    return base


def send_bark(key, title, body, url, level, environ=None, group="tapaukset"):
    """Push one message. Raises on any failure; callers log only the type."""
    payload = {"device_key": key, "title": title, "body": body, "url": url,
               "group": group, "level": level}
    request = urllib.request.Request(
        _base_url(environ) + "/push", data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - scheme checked above
        result = json.load(response)
    if result.get("code") != 200:
        raise RuntimeError("Bark refused the push")


def wants_bark(doc):
    return doc.get("bark_case_alerts") is True and valid_key(doc.get("bark_key"))


def push_case(db, doc, case, payload, type_label, environ=None, sender=None):
    """Push one new-case alert to an opted-in admin. Returns True when sent."""
    if not wants_bark(doc):
        return False
    sender = sender or send_bark
    since = utcnow() - timedelta(hours=1)
    recent = db.notifications.count_documents({"user_id": doc["_id"], "barked_at": {"$gte": since}})
    if recent >= HOURLY_CAP:
        return False
    running_num = payload.get("running_num") or ""
    try:
        sender(
            doc["bark_key"].strip(),
            f"Uusi tapaus #{running_num}",
            type_label,
            f"{SITE_URL}/admin/case/{case['_id']}/",
            level_for(case.get("type")),
            environ,
        )
    except Exception as error:
        logger.warning("Bark push failed for case %s (%s)", case.get("_id"), type(error).__name__)
        return False
    db.notifications.update_one({"_id": f"case:{case['_id']}:{doc['_id']}"}, {"$set": {"barked_at": utcnow()}})
    return True


# --- Other events: city admin applications and overdue moderation reviews -----
#
# These have no inbox notice to hang a push on, so each push is claimed in
# ``admin_alert_events`` (one row per event and admin, claimed before sending).
# A claimed event is never pushed twice, even when the send fails; the inbox,
# e-mail and the Hallinto lists stay the reliable record.

EVENTS = "admin_alert_events"
EVENT_LOOKBACK = timedelta(days=2)


def _claim(db, event_id, user_id, now):
    from pymongo.errors import DuplicateKeyError

    try:
        db[EVENTS].insert_one({"_id": f"{event_id}:{user_id}", "user_id": user_id,
                               "event": event_id, "claimed_at": now})
    except DuplicateKeyError:
        return False
    return True


def push_event(db, doc, event_id, title, body, url, level, environ=None, sender=None, now=None):
    """Push one event to an opted-in admin, once. Returns True when sent."""
    if not wants_bark(doc):
        return False
    now = now or utcnow()
    if db[EVENTS].count_documents({"user_id": doc["_id"], "claimed_at": {"$gte": now - timedelta(hours=1)}}) >= HOURLY_CAP:
        return False
    if not _claim(db, event_id, doc["_id"], now):
        return False
    try:
        (sender or send_bark)(doc["bark_key"].strip(), title, body, url, level, environ, "hallinto")
    except Exception as error:
        logger.warning("Bark push failed for event %s (%s)", event_id, type(error).__name__)
        db[EVENTS].update_one({"_id": f"{event_id}:{doc['_id']}"}, {"$set": {"ok": False}})
        return False
    db[EVENTS].update_one({"_id": f"{event_id}:{doc['_id']}"}, {"$set": {"ok": True}})
    return True


def _super_admins(db):
    from mielenosoitukset_fi.utils.system_teams import SUPER_ROLES, active_account

    docs = db.users.find({"$or": [{"global_admin": True}, {"role": {"$in": sorted(SUPER_ROLES)}}],
                          "bark_case_alerts": True})
    return [doc for doc in docs if active_account(doc) and wants_bark(doc)]


def deliver_application_alerts(db, now=None, environ=None, sender=None, limit=50):
    """Push new city admin applications to opted-in admins who may view them."""
    from mielenosoitukset_fi.utils import case_notifications
    from mielenosoitukset_fi.utils.city_admin_applications import CASE_TYPE

    now = now or utcnow()
    sent = 0
    cases = db.cases.find({"type": CASE_TYPE, "meta.closed": {"$ne": True},
                           "created_at": {"$gte": now - EVENT_LOOKBACK}}).sort("created_at", 1).limit(limit)
    for case in cases:
        for doc, _user in case_notifications.case_recipients(db, case["_id"]):
            if push_event(db, doc, f"application:{case['_id']}", "Uusi kaupunkiadminhakemus",
                          f"Hakemus #{case.get('running_num') or ''} odottaa käsittelyä",
                          f"{SITE_URL}/admin/case/{case['_id']}/", "active", environ, sender, now):
                sent += 1
    return sent


def deliver_review_alerts(db, now=None, environ=None, sender=None, limit=50):
    """Push to opted-in global admins when a moderation review passes its target or limit.

    Past the two-working-day target: ordinary push. Past the five-working-day
    limit: time-sensitive push. The text names no demonstration or person.
    """
    from mielenosoitukset_fi.utils.moderation_reviews import COLLECTION, OPEN_STATES

    now = now or utcnow()
    admins = _super_admins(db)
    if not admins:
        return 0
    sent = 0
    rows = db[COLLECTION].find({"status": {"$in": list(OPEN_STATES)}, "stage": "review",
                                "due_target": {"$lt": now}}).limit(limit)
    for row in rows:
        late = row.get("due_max") is not None and row["due_max"] < now
        stage, level, body = (("max", "timeSensitive", "Moderoinnin tarkistus ylitti viiden työpäivän rajan")
                              if late else ("target", "active", "Moderoinnin tarkistus ylitti kahden työpäivän tavoitteen"))
        for doc in admins:
            if push_event(db, doc, f"review-{stage}:{row['_id']}", "Tarkistus myöhässä", body,
                          f"{SITE_URL}/admin/demo/review/{row['demo_id']}", level, environ, sender, now):
                sent += 1
    return sent


def deliver_event_alerts(db, now=None, environ=None, sender=None):
    if not is_enabled(environ):
        return {"applications": 0, "reviews": 0}
    return {"applications": deliver_application_alerts(db, now, environ, sender),
            "reviews": deliver_review_alerts(db, now, environ, sender)}
