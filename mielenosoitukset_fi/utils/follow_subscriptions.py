"""Following tags and cities by e-mail (docs/follow-subscriptions.md, #117, #121).

A fourth list on the signup system of docs/fundraising-reminder.md. Go stores
signups in ``follow_subscriptions`` and consumes the one-time links. This module
mints the confirmation and unsubscribe tokens (only SHA-256 hashes are stored),
queues the plain-text mails through ``email_queue``, builds the digests of matching
public demonstrations, and purges the data.

Nothing here sends mail unless the flags below are set. Confirmations and
digests have separate flags so the new kind of mail can be switched on in two
steps. A digest is never one mail per demonstration: weekly digests go out on
Monday morning (Helsinki), instant digests batch what is new since the last one
and are held back by a frequency cap.
"""
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from pymongo import ReturnDocument

from mielenosoitukset_fi.emailer.EmailJob import EmailJob
from mielenosoitukset_fi.utils.cities import CITY_KEY_TO_NAME, normalize_city_key
from mielenosoitukset_fi.utils.fundraising_reminder import (
    CONFIRM_TTL, MAX_UNSUBSCRIBE_HASHES, PENDING_MAX_AGE, _mint, base_url,
)
from mielenosoitukset_fi.utils.logger import logger

COLLECTION = "follow_subscriptions"
KIND = "follow_subscription"
HELSINKI = ZoneInfo("Europe/Helsinki")

MAILS_FLAG = "FOLLOW_MAILS_ENABLED"
DIGEST_FLAG = "FOLLOW_DIGEST_ENABLED"

# A confirmed address is asked nothing more, but the subscription ends 24 months
# after the last confirmation so an abandoned mailbox is not mailed for ever.
SUBSCRIPTION_MONTHS = 24
MAX_EVENTS = 50
# Digest limits. Weekly: Monday from 09:00 Helsinki, covers Monday through
# Sunday inclusive. Instant: a batch at most every 6 hours and 3 per day, shows the
# next 60 days. Neither lists more than MAX_LISTED demonstrations in one mail.
INSTANT_HORIZON_DAYS = 60
INSTANT_MIN_GAP = timedelta(hours=6)
INSTANT_DAILY_CAP = 3
MAX_LISTED = 15
MAX_NOTIFIED = 400
WEEKLY_HOUR = 9


def _enabled(name, environ=None):
    """On by default since 29 November 2026; ``NAME=0`` (or false/no/off) switches it off."""
    value = (environ if environ is not None else os.environ).get(name, "")
    return str(value).strip().lower() not in ("0", "false", "no", "off")


def mails_enabled(environ=None):
    return _enabled(MAILS_FLAG, environ)


def digest_enabled(environ=None):
    return _enabled(DIGEST_FLAG, environ)


def _aware(value):
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _event(at, kind):
    return {"at": at, "type": kind}


def label(item):
    """Human text for a follow. Only validated site values reach a mail."""
    if item.get("kind") == "city":
        return CITY_KEY_TO_NAME.get(item.get("key"), item.get("key", ""))
    return f"#{item.get('key', '')}"


def _labels(items):
    return ", ".join(label(item) for item in items)


def _links(token, environ=None):
    base = base_url(environ)
    return (f"{base}/seuraa?seuranta=peru#t={token}",
            f"{base}/api/follow/unsubscribe?t={token}")


def _frequency_text(frequency):
    if frequency == "instant":
        return "Saat viestin, kun uusia mielenosoituksia ilmestyy (enintään kolme viestiä päivässä)."
    return "Saat viikoittain maanantaisin yhteenvedon uusista mielenosoituksista."


def confirmation_message(token, unsubscribe_token, follows, frequency, environ=None):
    base = base_url(environ)
    page, _ = _links(unsubscribe_token, environ)
    subject = "Vahvista mielenosoitusten seuranta: Mielenosoitukset.fi"
    body = (
        "Hei,\n\n"
        "tämä osoite annettiin Mielenosoitukset.fi:n sivulla, kun pyydettiin sähköpostia uusista mielenosoituksista. "
        "Seurattavaksi pyydettiin: " + _labels(follows) + ".\n\n"
        "Jos pyyntö oli sinun, vahvista se tästä linkistä:\n\n"
        f"{base}/seuraa?seuranta=vahvista#t={token}\n\n"
        "Linkki on voimassa 7 päivää ja toimii vain kerran. Ilman vahvistusta emme lähetä sinulle mitään "
        "ja poistamme osoitteen.\n\n"
        + _frequency_text(frequency) + " "
        "Voit lopettaa tilauksen milloin tahansa jokaisen viestin linkistä. "
        "Tilaus päättyy itsestään 24 kuukauden kuluttua viimeisestä vahvistuksesta. "
        "Osoitetta käytetään vain tähän tilaukseen.\n\n"
        "Jos et pyytänyt tätä, voit jättää viestin huomiotta tai poistaa osoitteen heti:\n"
        f"{page}\n\n"
        f"Tietosuoja: {base}/privacy\n\n"
        "Mielenosoitukset.fi\n"
    )
    return subject, body


def _queue_document(job_id, email, subject, body, unsubscribe_token, environ=None):
    _, one_click = _links(unsubscribe_token, environ)
    job = EmailJob(
        subject=subject, recipients=[email], body=body, html=None,
        extra_headers={
            "List-Unsubscribe": f"<{one_click}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    ).to_dict()
    job["_id"] = job_id
    job["kind"] = KIND
    return job


def send_confirmations(db, now=None, limit=100, environ=None):
    """Queue a confirmation mail for each row with follows waiting for one.

    The claim (``confirmation_sent_at``) is set atomically before the mail is
    queued, so two overlapping runs never queue two mails for one request. The
    mail names exactly the follows it confirms.
    """
    if not mails_enabled(environ):
        return {"enabled": False, "queued": 0}
    now = now or datetime.now(timezone.utc)
    rows = db[COLLECTION]
    queued = 0
    for _ in range(limit):
        confirm_token, confirm_hash = _mint()
        unsubscribe_token, unsubscribe_hash = _mint()
        row = rows.find_one_and_update(
            {"pending_follows.0": {"$exists": True},
             "confirmation_requested_at": {"$ne": None}, "confirmation_sent_at": None},
            {"$set": {"confirmation_sent_at": now, "confirm_hash": confirm_hash,
                      "confirm_expires_at": now + CONFIRM_TTL},
             "$inc": {"confirmation_count": 1},
             "$push": {"unsubscribe_hashes": {"$each": [unsubscribe_hash], "$slice": -MAX_UNSUBSCRIBE_HASHES},
                       "events": {"$each": [_event(now, "confirmation_queued")], "$slice": -MAX_EVENTS}}},
            sort=[("confirmation_requested_at", 1)], return_document=ReturnDocument.AFTER,
        )
        if row is None:
            break
        frequency = row.get("pending_frequency") or row.get("frequency") or "weekly"
        subject, body = confirmation_message(confirm_token, unsubscribe_token, row.get("pending_follows", []),
                                             frequency, environ)
        try:
            db.email_queue.insert_one(_queue_document(
                f"follow-confirm:{row['_id']}:{row.get('confirmation_count', 1)}",
                row["email"], subject, body, unsubscribe_token, environ))
            queued += 1
        except Exception as error:
            # Name only the error type: a traceback could print the document, which holds the raw token.
            logger.error("Could not queue a follow confirmation (%s)", type(error).__name__)
            rows.update_one({"_id": row["_id"]}, {
                "$set": {"confirmation_sent_at": None},
                "$inc": {"confirmation_count": -1},
                "$unset": {"confirm_hash": "", "confirm_expires_at": ""},
                "$pull": {"unsubscribe_hashes": unsubscribe_hash}})
            break
    return {"enabled": True, "queued": queued}


# ---------------------------------------------------------------- digests

def _visible_filter(today, until):
    """Public, upcoming, not cancelled demonstrations (same rule as the public API)."""
    return {
        "approved": True,
        "hide": {"$in": [None, False]}, "rejected": {"$in": [None, False]},
        "cancelled": {"$ne": True},
        "date": {"$gte": today, "$lte": until},
    }


def _tags_of(demo):
    tags = [str(tag).strip().lower() for tag in (demo.get("tags") or []) if isinstance(tag, str)]
    for translated in (demo.get("translations") or {}).values():
        if isinstance(translated, dict):
            tags.extend(str(tag).strip().lower() for tag in (translated.get("tags") or []) if isinstance(tag, str))
    return set(tags)


def _matches(demo, follows):
    tags = _tags_of(demo)
    city_key = demo.get("city_key") or normalize_city_key(demo.get("city"))
    for item in follows:
        if item.get("kind") == "city" and item.get("key") == city_key:
            return True
        if item.get("kind") == "tag" and item.get("key") in tags:
            return True
    return False


def _upcoming(db, today, until):
    fields = {"title": 1, "date": 1, "start_time": 1, "city": 1, "city_key": 1, "address": 1, "tags": 1, "translations": 1}
    return list(db.demonstrations.find(_visible_filter(today, until), fields).sort([("date", 1), ("start_time", 1)]).limit(2000))


def _demo_line(demo, environ=None):
    base = base_url(environ)
    when = str(demo.get("date", ""))
    try:
        day = datetime.strptime(when, "%Y-%m-%d")
        when = f"{day.day}.{day.month}.{day.year}"
    except ValueError:
        pass
    clock = str(demo.get("start_time") or "")[:5]
    where = ", ".join(part for part in (demo.get("city"), demo.get("address")) if part)
    return (f"{when}{' klo ' + clock if clock else ''}: {demo.get('title', '')}\n"
            f"  {where}\n  {base}/demonstration/{demo['_id']}")


def digest_message(follows, demos, unsubscribe_token, weekly, environ=None):
    base = base_url(environ)
    page, _ = _links(unsubscribe_token, environ)
    shown = demos[:MAX_LISTED]
    more = len(demos) - len(shown)
    subject = ("Viikon mielenosoitukset" if weekly else "Uusia mielenosoituksia") + ": " + _labels(follows)[:80]
    lines = "\n\n".join(_demo_line(demo, environ) for demo in shown)
    body = (
        "Hei,\n\n"
        "tässä mielenosoitukset, jotka vastaavat seuraamiasi: " + _labels(follows) + ".\n\n"
        + lines + "\n\n"
        + (f"Lisäksi {more} muuta: {base}/\n\n" if more > 0 else "")
        + "Lopeta tilaus tai muuta seurantoja:\n"
        f"{page}\n"
        f"Uusi tilaus ja muutokset: {base}/seuraa\n\n"
        f"Tietosuoja: {base}/privacy\n\n"
        "Mielenosoitukset.fi\n"
    )
    return subject, body


def _week_key(now_local):
    year, week, _ = now_local.isocalendar()
    return f"{year}-W{week:02d}"


def send_digests(db, now=None, dry_run=False, limit=500, environ=None):
    """Queue the weekly and instant digests; every row at most once per period.

    Weekly rows are handled on Mondays from 09:00 Helsinki: the row is claimed
    atomically with the ISO week key, so a second run, a restart or an overlap
    never mails twice. Instant rows are held back by a minimum gap and a daily
    cap, and their first run only records what already exists (a silent
    baseline), so subscribing never triggers a flood. Only instant alerts exclude previously announced demonstrations.
    Weekly digests include all matches for the current week up to the list limit.
    """
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(HELSINKI)
    if not dry_run and not digest_enabled(environ):
        return {"enabled": False, "queued": 0}
    rows = db[COLLECTION]
    today = local.date().isoformat()
    upcoming_instant = _upcoming(db, today, (local + timedelta(days=INSTANT_HORIZON_DAYS)).date().isoformat())
    result = {"enabled": True, "dry_run": dry_run, "queued": 0, "weekly": 0, "instant": 0, "baselined": 0, "empty": 0}

    weekly_due = local.weekday() == 0 and local.hour >= WEEKLY_HOUR
    key = _week_key(local)
    if weekly_due:
        # The date filter includes both endpoints. Today is Monday in Helsinki.
        sunday = local.date() + timedelta(days=6)
        upcoming_weekly = _upcoming(db, today, sunday.isoformat())
        query = {"status": "confirmed", "frequency": "weekly", "follows.0": {"$exists": True},
                 "last_weekly_key": {"$ne": key}}
        if dry_run:
            for row in rows.find(query).limit(limit):
                _digest_row(db, row, upcoming_weekly, True, now, True, result, environ)
        else:
            for _ in range(limit):
                row = rows.find_one_and_update(
                    query, {"$set": {"last_weekly_key": key}}, return_document=ReturnDocument.AFTER)
                if row is None:
                    break
                _digest_row(db, row, upcoming_weekly, True, now, False, result, environ)
    # Instant rows.
    day_start = now - timedelta(hours=24)
    cursor = rows.find({"status": "confirmed", "frequency": "instant", "follows.0": {"$exists": True}}).limit(limit)
    for row in cursor:
        sent = [_aware(item) for item in row.get("digest_sent_at", []) if _aware(item) and _aware(item) > day_start]
        if row.get("instant_baseline_at") is None:
            if not dry_run:
                notified = [str(demo["_id"]) for demo in upcoming_instant if _matches(demo, row["follows"])]
                rows.update_one({"_id": row["_id"], "instant_baseline_at": None}, {
                    "$set": {"instant_baseline_at": now},
                    "$push": {"notified": {"$each": notified, "$slice": -MAX_NOTIFIED},
                              "events": {"$each": [_event(now, "baseline")], "$slice": -MAX_EVENTS}}})
            result["baselined"] += 1
            continue
        if len(sent) >= INSTANT_DAILY_CAP or (sent and now - max(sent) < INSTANT_MIN_GAP):
            continue
        _digest_row(db, row, upcoming_instant, False, now, dry_run, result, environ)
    return result


def _digest_row(db, row, upcoming, weekly, now, dry_run, result, environ=None):
    rows = db[COLLECTION]
    # The ISO week claim prevents duplicate weekly mail. Earlier previews
    # and instant baselines must not hide an event during its actual week.
    notified = set() if weekly else set(row.get("notified", []))
    fresh = [demo for demo in upcoming if str(demo["_id"]) not in notified and _matches(demo, row.get("follows", []))]
    if not fresh:
        result["empty"] += 1
        return
    result["weekly" if weekly else "instant"] += 1
    if dry_run:
        return
    unsubscribe_token, unsubscribe_hash = _mint()
    subject, body = digest_message(row["follows"], fresh, unsubscribe_token, weekly, environ)
    listed = [str(demo["_id"]) for demo in fresh[:MAX_LISTED]]
    # Claim first, then queue: a crash in between loses one digest rather than risking a double one.
    claim = {"_id": row["_id"]}
    if not weekly:
        # Instant rows are claimed against the last claim they were read with.
        claim["last_instant_claim"] = row.get("last_instant_claim")
    update = {"$push": {
        "notified": {"$each": listed, "$slice": -MAX_NOTIFIED},
        "unsubscribe_hashes": {"$each": [unsubscribe_hash], "$slice": -MAX_UNSUBSCRIBE_HASHES},
        "digest_sent_at": {"$each": [now], "$slice": -10},
        "events": {"$each": [_event(now, "weekly_digest" if weekly else "instant_digest")], "$slice": -MAX_EVENTS}}}
    if not weekly:
        update["$set"] = {"last_instant_claim": now}
    claimed = rows.update_one(claim, update)
    if claimed.matched_count != 1:
        return
    stamp = now.strftime("%Y%m%d%H%M%S")
    job_id = f"follow-digest:{row['_id']}:{row.get('last_weekly_key') if weekly else stamp}"
    try:
        db.email_queue.insert_one(_queue_document(job_id, row["email"], subject, body, unsubscribe_token, environ))
        result["queued"] += 1
    except Exception as error:
        # A duplicate id means this digest was already queued; any other failure loses only this one.
        logger.error("Could not queue a follow digest (%s)", type(error).__name__)


# --------------------------------------------------------------- retention

def _subscription_end(now):
    return now - timedelta(days=SUBSCRIPTION_MONTHS * 30)


def purge(db, now=None, dry_run=False):
    """Delete expired data; safe to run daily and without any flag.

    - Rows that never got a confirmed follow, older than 14 days.
    - Waiting follows whose link expired a week ago (the confirmed ones stay).
    - Subscriptions 24 months after their last confirmation (``confirmed_at`` is
      set again whenever a confirmation link is used, so confirming new follows
      renews it).
    """
    now = now or datetime.now(timezone.utc)
    rows = db[COLLECTION]
    pending_filter = {"status": "pending", "created_at": {"$lt": now - PENDING_MAX_AGE}}
    stale_pending = {"status": "confirmed", "pending_follows.0": {"$exists": True},
                     "confirm_expires_at": {"$lt": now - timedelta(days=7)}}
    ended = {"status": "confirmed", "confirmed_at": {"$lt": _subscription_end(now)}}
    result = {"dry_run": dry_run, "pending_expired": 0, "waiting_follows_expired": 0, "subscriptions_ended": 0}
    if dry_run:
        result["pending_expired"] = rows.count_documents(pending_filter)
        result["waiting_follows_expired"] = rows.count_documents(stale_pending)
        result["subscriptions_ended"] = rows.count_documents(ended)
        return result
    result["pending_expired"] = rows.delete_many(pending_filter).deleted_count
    result["waiting_follows_expired"] = rows.update_many(stale_pending, {
        "$set": {"pending_follows": []}, "$unset": {"confirm_hash": "", "confirm_expires_at": "", "pending_frequency": ""}}).modified_count
    result["subscriptions_ended"] = rows.delete_many(ended).deleted_count
    return result


def report(db, now=None):
    """Counts for the dry run; reads only."""
    rows = db[COLLECTION]
    return {
        "confirmed": rows.count_documents({"status": "confirmed"}),
        "weekly": rows.count_documents({"status": "confirmed", "frequency": "weekly"}),
        "instant": rows.count_documents({"status": "confirmed", "frequency": "instant"}),
        "pending": rows.count_documents({"status": "pending"}),
        "queue_waiting": db.email_queue.count_documents({"kind": KIND, "status": "pending"}),
        "queue_stuck_or_failed": db.email_queue.count_documents(
            {"kind": KIND, "status": {"$in": ["failed", "in_flight"]}}),
    }
