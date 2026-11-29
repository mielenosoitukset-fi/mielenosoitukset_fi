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
