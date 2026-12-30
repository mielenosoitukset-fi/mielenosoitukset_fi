"""Review of site admin accounts twice a year (decided in Hallinto, enforced here).

Review rounds end on 1.1. and 1.7. (Helsinki midnight); the first is 1.1.2027.
Every account with elevated rights gets ``access_review`` on its user document
with the next round's deadline. A Hallinto decision confirms it (order kind
``access_review``, see ``admin/flask_orders``) and moves the deadline one round
on. A timely reply keeps access available during processing. With enforcement
enabled, missing the deadline pauses use until the holder answers and OT
approves reactivation. Roles are never deleted by a deadline.
Confirming is only possible in the 45 days before a deadline (or
when never confirmed), so rounds cannot be skipped ahead. Re-running ``stamp``
picks up accounts elevated since.

Pausing access requires ``ACCESS_REVIEW_ENFORCE``. Messages have separate switches. Olivia's account
and the ids in ``ACCESS_REVIEW_PROTECTED`` never lapse, so the site cannot be
locked out.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Optional

from bson import ObjectId
from flask import current_app, has_app_context

from mielenosoitukset_fi.utils.time_utils import utcnow

FIELD = "access_review"
HELSINKI = ZoneInfo("Europe/Helsinki")
# 1.1.2027 00:00 Helsinki, as naive UTC (the storage contract): the first round.
DEADLINE = datetime(2026, 12, 31, 22, 0, 0)
WINDOW_DAYS = 45  # Confirming opens this long before a deadline.
MIN_NOTICE_DAYS = 30  # A round closer than this is skipped for newly stamped accounts.
REMINDER_DAYS = (30, 14, 7, 3, 1)
# role "admin" alone is not listed: organisation admins carry it too (see User.has_site_wide_admin_reach);
# an admin with site-wide permissions is caught by the permission check below.
SITE_ROLES = {"translator": "Kääntäjä", "city_admin": "Kaupunkiylläpitäjä",
              "global_admin": "Pääkäyttäjä", "superuser": "Superuser", "god": "God"}
TRANSLATION = {"TRANSLATE_DEMO", "REVIEW_DEMO_TRANSLATIONS", "TRANSLATE_UI", "REVIEW_UI_TRANSLATIONS"}


def _config(key, default=None):
    if has_app_context():
        return current_app.config.get(key, default)
    return os.environ.get(key, default)


def enforced() -> bool:
    value = _config("ACCESS_REVIEW_ENFORCE", False)
    return value if isinstance(value, bool) else str(value).lower() in {"1", "true", "on", "yes"}


def protected_ids() -> set[str]:
    raw = _config("ACCESS_REVIEW_PROTECTED", "") or ""
    ids = set(raw if isinstance(raw, (list, tuple, set)) else str(raw).replace(",", " ").split())
    olivia = _config("OVERRIDE_OLIVIA_USER_ID")
    if olivia:
        ids.add(str(olivia))
    return {str(ObjectId(str(i))) for i in ids if ObjectId.is_valid(str(i))}


def _to_naive_utc(moment: datetime) -> datetime:
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


def next_round(after: datetime) -> datetime:
    """The first 1.1. or 1.7. (Helsinki midnight, naive UTC) strictly after ``after``."""
    local = after.replace(tzinfo=timezone.utc).astimezone(HELSINKI)
    year = local.year
    for candidate in (datetime(year, 1, 1), datetime(year, 7, 1), datetime(year + 1, 1, 1)):
        moment = _to_naive_utc(candidate.replace(tzinfo=HELSINKI))
        if moment > after:
            return moment
    raise AssertionError("unreachable")


def _deadline(review: dict) -> datetime:
    return review.get("deadline") or DEADLINE


def is_open(review: dict, now: datetime) -> bool:
    """Waiting for a decision: never confirmed, or the deadline is near."""
    return not review.get("confirmed_at") or _deadline(review) - now <= timedelta(days=WINDOW_DAYS)


# OT's stable Hallinto identity, also used in its authority imports.
OT_GROUP_ID = "a02445e4-6729-4ff7-a726-87a129065050"


def answered(review: dict) -> bool:
    c = review.get("contact") or {}
    if (c.get("round") != _deadline(review) or c.get("reply") not in ("keep", "drop")
            or not isinstance(c.get("reply_at"), datetime)):
        return False
    # A legacy late hand entry must not hide the sign-in question.
    return ((c.get("first_answer_at") or c["reply_at"]) < _deadline(review)
            or c.get("via") in ("link", "login"))


def _overdue(review: dict, now: datetime) -> bool:
    if now < _deadline(review):
        return False
    if not answered(review):
        return True
    c = review["contact"]
    return (c.get("first_answer_at") or c["reply_at"]) >= _deadline(review)


def lapsed_doc(doc: dict, now: Optional[datetime] = None) -> bool:
    """Pause only the use of unreviewed rights. No grants are deleted."""
    review = (doc or {}).get(FIELD) or {}
    return bool(review.get("required") and enforced() and str(doc.get("_id")) not in protected_ids()
                and _overdue(review, now or utcnow()))


def needs_reply(doc: dict, now: Optional[datetime] = None, *, db=None) -> bool:
    """A real answer ends the sign-in prompt, independently of OT's decision."""
    return (lapsed_doc(doc, now) and not answered(doc[FIELD])
            and (db is None or bool(holds(db, doc))))


def holds(db, doc: dict) -> list[str]:
    """Plain Finnish labels for every source of site-wide or scoped admin rights."""
    from mielenosoitukset_fi.utils.duty_shifts import is_moderator
    from mielenosoitukset_fi.utils.scope_grants import live_grant_filter
    from mielenosoitukset_fi.utils.system_teams import user_team_access

    labels = []
    role = doc.get("role")
    if role in SITE_ROLES:
        labels.append(SITE_ROLES[role])
    if doc.get("global_admin") is True and role not in {"global_admin", "god", "superuser"}:
        labels.append("Pääkäyttäjälippu")
    perms = set(doc.get("global_permissions") or [])
    if perms - TRANSLATION - {p for p in perms if str(p).startswith("API_")}:
        labels.append("Yleisoikeudet (koko sivusto)")
    elif perms & TRANSLATION:
        labels.append("Kääntäjä")
    if any(str(p).startswith("API_") for p in perms):
        labels.append("API-käyttö")
    uid = doc["_id"]
    grants = list(db.admin_scope_grants.find({"user_id": {"$in": [uid, str(uid)]}, **live_grant_filter()}))
    if grants:
        labels.append("Kaupunki- tai aluekohtaiset oikeudet")
    if is_moderator(db, uid):
        labels.append("Kansallinen moderaattori")
    team = user_team_access(db, uid)
    if "national" in team:
        labels.append("Kansallinen tiimi (koko sivusto)")
    if "board" in team:
        labels.append("Hallituksen tiimi")
    return list(dict.fromkeys(labels))


def stamp(db, apply: bool = False, now: Optional[datetime] = None) -> dict:
    """Mark every active account with admin rights. Dry run unless ``apply``."""
    now = now or utcnow()
    due = next_round(now)
    if due - now < timedelta(days=MIN_NOTICE_DAYS):
        due = next_round(due)
    rows, stamped = [], 0
    for doc in db.users.find({"active": {"$ne": False}}):
        labels = holds(db, doc)
        if not labels:
            continue
        existing = doc.get(FIELD) or {}
        rows.append({"id": str(doc["_id"]), "username": doc.get("username"), "holds": labels,
                     "state": ("open" if not existing.get("required") or is_open(existing, now) else "confirmed")})
        if apply and not existing.get("required"):
            db.users.update_one({"_id": doc["_id"], f"{FIELD}.required": {"$ne": True}},
                                {"$set": {FIELD: {"required": True, "deadline": due, "stamped_at": now,
                                                  "holds": labels}}})
            stamped += 1
    return {"applied": apply, "holders": len(rows), "newly_stamped": stamped, "accounts": rows}


# Roles an order of kind role_removal can take away (admin/flask_orders.REMOVABLE_ROLES).
REMOVABLE = ("city_admin", "admin", "global_admin", "superuser", "god")


def removable_roles(db, doc: dict) -> list[str]:
    """Machine role names the account holds now that a role_removal order would take away."""
    from mielenosoitukset_fi.utils.scope_grants import live_grant_filter

    uid = doc["_id"]
    roles = []
    if doc.get("role") in REMOVABLE:
        roles.append(doc["role"])
    # Access that comes from the national system team counts as global admin
    # (the removal itself sees it the same way, admin/flask_orders).
    from mielenosoitukset_fi.users.models import User

    team = "national" in User.from_db(doc).system_team_access and doc.get("role") not in ("superuser", "god")
    if (doc.get("global_admin") is True or team) and "global_admin" not in roles:
        roles.append("global_admin")
    if "city_admin" not in roles and db.admin_scope_grants.count_documents(
            {"user_id": {"$in": [uid, str(uid)]}, "scope_type": "city", **live_grant_filter()}, limit=1):
        roles.append("city_admin")
    return roles


EVIDENCE_MONTHS = 6


def _iso(moment) -> Optional[str]:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None


def evidence(db, doc: dict, now: datetime) -> dict:
    """Use of the account in the last six months, for judging whether the rights are still needed.

    Counts demonstration audit entries the person made themselves (not automatic ones).
    No addresses, no content.
    """
    since = now - timedelta(days=30 * EVIDENCE_MONTHS)
    mine = {"user_id": str(doc["_id"]), "automatic": {"$ne": True}}
    last = db.demo_audit_logs.find_one(mine, {"timestamp": 1}, sort=[("timestamp", -1)])
    recent = list(db.demo_audit_logs.find({**mine, "timestamp": {"$gte": since}}, {"demo_id": 1}))
    demo_ids = sorted({r.get("demo_id") for r in recent if r.get("demo_id")})
    cities = set()
    valid = [ObjectId(d) for d in demo_ids if ObjectId.is_valid(d)]
    if valid:
        for d in db.demonstrations.find({"_id": {"$in": valid}}, {"city": 1}):
            if d.get("city"):
                cities.add(str(d["city"]))
    return {"last_login": _iso(doc.get("last_login")), "last_admin_action": _iso((last or {}).get("timestamp")),
            "admin_actions_6m": len(recent), "demos_handled_6m": len(demo_ids), "cities_handled": sorted(cities)}


def hallinto_list(db, now: Optional[datetime] = None) -> list[dict]:
    """Stamped accounts for Hallinto's review list. No email addresses."""
    now = now or utcnow()
    protected = protected_ids()
    items = []
    for doc in db.users.find({f"{FIELD}.required": True}).sort("username", 1):
        review = doc[FIELD]
        current = holds(db, doc)
        # An account that lost all its reviewable rights (role removal, a Flask removal) is
        # no longer open: Hallinto closes its review case.
        state = ("removed" if not current
                 else "protected" if str(doc["_id"]) in protected and is_open(review, now)
                 else "awaiting_ot" if _overdue(review, now) and answered(review)
                 else "awaiting_reply" if _overdue(review, now)
                 else "open" if is_open(review, now) else "confirmed")
        items.append({"id": str(doc["_id"]), "username": doc.get("username"),
                      "name": doc.get("displayname") or "", "holds": current or review.get("holds") or [],
                      "roles": removable_roles(db, doc), "contact": contact_view(review), "evidence": evidence(db, doc, now),
                      "state": state, "deadline": _deadline(review).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "decision": review.get("decision_id") or ""})
    return items


def _eligible(db, doc, now, review_deadline, review_reply_at, reactivation_group_id):
    review = (doc or {}).get(FIELD) or {}
    if not review.get("required") or not is_open(review, now) or not answered(review):
        return False
    contact = contact_view(review)
    if (contact["reply"] != "keep" or contact["situation"] == "partial"
            or _iso(_deadline(review)) != review_deadline or contact["reply_at"] != review_reply_at):
        return False
    if _overdue(review, now) and str(doc["_id"]) not in protected_ids():
        if reactivation_group_id != OT_GROUP_ID or contact["via"] not in ("login", "link"):
            return False
    elif reactivation_group_id is not None:
        return False
    return bool(holds(db, doc))


def confirm(db, accounts: list[str], *, decision_id: str, decision_revision: int, order_id: str,
            actor_id, review_deadline: str, review_reply_at: str, reactivation_group_id=None) -> bool:
    """Advance exactly one reviewed round. Never let a stale order restore privileges."""
    if len(accounts) != 1 or str(actor_id) in accounts:
        return False
    now = utcnow()
    doc = db.users.find_one({"_id": ObjectId(accounts[0])})
    review = (doc or {}).get(FIELD) or {}
    if review.get("order_id") == order_id:
        return True
    if not _eligible(db, doc, now, review_deadline, review_reply_at, reactivation_group_id):
        return False
    changes = {"deadline": next_round(max(_deadline(review), now)), "confirmed_at": now,
               "decision_id": decision_id, "decision_revision": decision_revision, "order_id": order_id,
               "confirmed_by": str(actor_id), "reactivation_group_id": reactivation_group_id,
               "confirmed_reply_at": review["contact"]["reply_at"]}
    result = db.users.update_one(
        {"_id": doc["_id"], f"{FIELD}.required": True, f"{FIELD}.deadline": review["deadline"],
         f"{FIELD}.contact": review["contact"]},
        {"$set": {f"{FIELD}.{key}": value for key, value in changes.items()}})
    return result.matched_count == 1


def confirmed_accounts(db, accounts: list[str], order_id: str) -> list[str]:
    ids = [ObjectId(a) for a in accounts]
    return sorted(str(d["_id"]) for d in db.users.find({"_id": {"$in": ids}, f"{FIELD}.order_id": order_id}, {"_id": 1}))


def confirmable(db, accounts: list[str], now: Optional[datetime] = None, *,
                review_deadline=None, review_reply_at=None, reactivation_group_id=None) -> bool:
    if len(accounts) != 1:
        return False
    doc = db.users.find_one({"_id": ObjectId(accounts[0])})
    return _eligible(db, doc, now or utcnow(), review_deadline, review_reply_at, reactivation_group_id)


def _local_day(moment: datetime):
    return moment.replace(tzinfo=timezone.utc).astimezone(HELSINKI).date()


def _reminder_slot(review: dict, now: datetime) -> Optional[int]:
    """The latest milestone only. Use Helsinki dates even for runs late in the day."""
    deadline = _deadline(review)
    if not is_open(review, now) or answered(review):
        return None
    left = (_local_day(deadline) - _local_day(now)).days
    if left > WINDOW_DAYS:
        return None
    slot = -(abs(left) // 7 * 7) if left <= 0 else min(n for n in (WINDOW_DAYS, *REMINDER_DAYS) if n >= left)
    since = _local_day(deadline) - timedelta(days=slot)
    contact = review.get("contact") or {}
    last = review.get("reminder") or {}
    for entry, field in ((contact, "at"), (contact, "followup_at"), (last, "at")):
        if entry.get("round") == deadline and entry.get(field) and _local_day(entry[field]) >= since:
            return None
    return slot


def _mail_enabled() -> bool:
    key = _config("SECRET_KEY")
    return contact_enabled() and bool(key) and key != "secret_key"


def _queue_reminder(db, doc: dict, slot: Optional[int], now: datetime, labels: list[str], *,
                    by: str = "automatic", followup: bool = False) -> bool:
    """Claim the slot on the user. Successful delivery deletes the queue document."""
    from mielenosoitukset_fi.emailer.EmailJob import EmailJob

    review = doc[FIELD]
    deadline = _deadline(review)
    first = contact_view(review) is None
    subject, body = contact_message(doc, reply_url(doc), now=now, reminder=not first, labels=labels, followup=followup)
    job = EmailJob(subject, [doc["email"]], body=body, extra_headers={"Reply-To": reply_to()}).to_dict()
    key = f"access-review:{deadline:%Y%m%d}:{slot}:{doc['_id']}"
    if first:
        # Share the first invitation's key with the manual Hallinto contact.
        key = f"access-review-contact:{deadline:%Y%m%d}:{doc['_id']}"
    reserved = {**review, "reminder": {"round": deadline, "slot": slot, "at": now}}
    if first:
        reserved["contact"] = {"round": deadline, "at": now, "by": by,
                               "reply": "", "reply_at": None, "note": ""}
    elif followup:
        key = f"access-review-contact-link:{deadline:%Y%m%d}:{doc['_id']}"
        reserved["contact"] = {**review["contact"], "followup_at": now}
    # Don't overwrite a reply, manual contact, changed address or new round.
    guard = {"_id": doc["_id"], "active": {"$ne": False}, "email": doc["email"], FIELD: review}
    if not db.users.update_one(guard, {"$set": {FIELD: reserved}}).modified_count:
        return False
    try:
        inserted = db.email_queue.update_one({"_id": key}, {"$setOnInsert": job}, upsert=True)
    except Exception:
        # Release only this reservation. Never undo an answer recorded meanwhile.
        db.users.update_one({"_id": doc["_id"], FIELD: reserved}, {"$set": {FIELD: review}})
        raise
    return inserted.upserted_id is not None


def send_reminders(db, now: Optional[datetime] = None, dry_run: bool = True) -> dict:
    """Invite at 45 days, remind before the deadline and weekly while unanswered."""
    now = now or utcnow()
    protected = protected_ids()
    enabled = _mail_enabled()
    queued = due = no_address = 0
    for doc in db.users.find({f"{FIELD}.required": True, "active": {"$ne": False}}):
        if str(doc["_id"]) in protected:
            continue
        slot = _reminder_slot(doc[FIELD], now)
        if slot is None:
            continue
        labels = holds(db, doc)
        if not labels:
            continue
        if not doc.get("email"):
            no_address += 1
            continue
        due += 1
        if enabled and not dry_run and _queue_reminder(db, doc, slot, now, labels):
            queued += 1
    return {"due": due, "queued": queued, "dry_run": dry_run, "enabled": enabled, "no_address": no_address}


def reminder_job():
    """Only the scheduler has a second opt-in. The CLI requires explicit --send."""
    from mielenosoitukset_fi.database_manager import DatabaseManager

    value = _config("ACCESS_REVIEW_REMINDERS_ENABLED", False)
    if str(value).lower() not in {"1", "true", "on", "yes"} or not _mail_enabled():
        return
    return send_reminders(DatabaseManager.get_instance().get_db(), dry_run=False)


# --- "Ota yhteyttä": ask the holder whether they still need the rights -------------------------

# What a holder can answer. Each situation maps to the coarse reply (keep, drop, none) that older callers know.
# Same set as Hallinto's account review panel.
SITUATIONS = {
    "needs": ("keep", "tarvitsen oikeuksia ja käytän niitä"),
    "keep_idle": ("keep", "haluan pitää oikeudet, mutta en tarvitse niitä aktiivisesti"),
    "partial": ("keep", "tarvitsen vain osaa oikeuksista (kerro mitä)"),
    "give_up": ("drop", "haluan luopua oikeuksista"),
    "inactive": ("drop", "olen tilapäisesti poissa (kerro, mihin asti)"),
    "no_answer": ("none", "ei vastannut"),
    "unreachable": ("none", "ei ole tavoitettavissa"),
}
REPLIES = ("keep", "drop", "none")


class ContactError(Exception):
    def __init__(self, code: str, status: int = 409):
        super().__init__(code)
        self.code, self.status = code, status


def contact_enabled() -> bool:
    value = _config("ACCESS_REVIEW_CONTACT_ENABLED", False)
    return value if isinstance(value, bool) else str(value).lower() in {"1", "true", "on", "yes"}


def _reply_version(moment):
    return moment.isoformat(timespec="milliseconds") + "Z" if moment else ""


def contact_view(review: dict) -> Optional[dict]:
    """The contact made in the current round, or None. Older rounds do not count."""
    c = review.get("contact")
    if not c or c.get("round") != _deadline(review):
        return None
    fmt = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ") if t else ""
    return {"at": fmt(c.get("at")), "by": c.get("by") or "", "reply": c.get("reply") or "",
            "situation": c.get("situation") or "", "roles": list(c.get("roles") or []), "until": c.get("until") or "",
            "reply_at": _reply_version(c.get("reply_at")), "note": c.get("note") or "", "via": c.get("via") or "",
            "followup_at": fmt(c.get("followup_at"))}


# Replies to the mail go to the Hallinto mailbox (not tuki@: that feeds the shared cases box); the holder can
# also answer with a signed link. Set ACCESS_REVIEW_REPLY_TO to change the address.
DEFAULT_REPLY_TO = "hallinto@mielenosoitukset.fi"


def reply_to() -> str:
    return _config("ACCESS_REVIEW_REPLY_TO") or DEFAULT_REPLY_TO


REPLY_SALT = "access-review-reply-v1"
REPLY_MAX_AGE = 120 * 24 * 3600


def _reply_serializer():
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(_config("SECRET_KEY") or "", salt=REPLY_SALT)


def reply_token(doc: dict) -> str:
    """Signed link token for one account and one round. Needs no sign-in; answers only that round."""
    return _reply_serializer().dumps({"u": str(doc["_id"]), "d": f"{_deadline(doc[FIELD]):%Y%m%d}"})


def reply_doc(db, token, now: Optional[datetime] = None) -> Optional[dict]:
    """The account a link token belongs to, if the token is genuine, current and the review still open."""
    from itsdangerous import BadSignature
    if not _config("SECRET_KEY") or _config("SECRET_KEY") == "secret_key":
        return None
    if not isinstance(token, str) or not token or len(token) > 512:
        return None
    try:
        data = _reply_serializer().loads(token, max_age=REPLY_MAX_AGE)
        doc = _open_doc(db, data["u"], now or utcnow())
    except (BadSignature, KeyError, TypeError, ContactError):
        return None
    return doc if data.get("d") == f"{_deadline(doc[FIELD]):%Y%m%d}" else None


def reply_url(doc: dict) -> str:
    base = (_config("ACCESS_REVIEW_REPLY_BASE") or "https://mielenosoitukset.fi").rstrip("/")
    return f"{base}/ylla-vastaus/{reply_token(doc)}"


def contact_message(doc: dict, link: Optional[str] = None, followup: bool = False, *,
                    now: Optional[datetime] = None, reminder: bool = False,
                    labels: Optional[list[str]] = None) -> tuple[str, str]:
    deadline = _deadline(doc[FIELD])
    late = (now or utcnow()) >= deadline
    last_day = _local_day(deadline - timedelta(seconds=1))
    date = f"{last_day.day}.{last_day.month}.{last_day.year}"
    subject = "Tarvitsetko edelleen Mielenosoitukset.fi-sivuston ylläpito-oikeuksia?"
    if reminder or late:
        subject = "Muistutus ylläpito-oikeuksistasi Mielenosoitukset.fi-sivustolla"
    if late:
        timing = f"Vastausaika päättyi {date}, mutta voit yhä vastata."
        effect = ("Ylläpito-oikeutesi ovat nyt poissa käytöstä. Jos et vastaa nyt, sinun on vastattava "
                  "seuraavan kirjautumisen yhteydessä. Vastauksesi jälkeen operatiivinen tiimi (OT) "
                  "päättää, saatko oikeudet takaisin. Oikeudet palautuvat vasta, kun OT vahvistaa ne.")
    else:
        timing = f"Vastaa viimeistään {date} Suomen aikaa."
        effect = ("Jos vastaat ajoissa, nykyiset oikeutesi pysyvät käytössä tarkistuksen ajan. "
                  "Jos et vastaa ajoissa, ylläpito-oikeutesi menevät pois käytöstä ja sinun on vastattava "
                  "seuraavan kirjautumisen yhteydessä. Myöhästyneen vastauksen jälkeen oikeudet palautuvat "
                  "vasta, kun operatiivinen tiimi (OT) vahvistaa ne.")
    if not enforced():
        effect = "Määräajan ylittyminen ei tällä hetkellä keskeytä oikeuksiasi automaattisesti."
    labels = holds_labels(doc) if labels is None else labels
    display = {"Pääkäyttäjälippu": "Pääkäyttäjän oikeudet"}
    rights = "\n".join(f"– {display.get(label, label)}" for label in labels) or "– Ylläpito-oikeudet"
    intro = "Tässä on henkilökohtainen vastauslinkkisi. " if followup else ""
    question = "Tarvitsetko edelleen ylläpito-oikeuksiasi?"
    if followup and (doc[FIELD].get("contact") or {}).get("situation") == "partial":
        subject = "Tarkista jäljellä olevat ylläpito-oikeutesi"
        timing = "Aiempi vastauksesi on tallessa."
        if not _overdue(doc[FIELD], now or utcnow()):
            effect = "Jäljellä olevat oikeutesi pysyvät käytössä tarkistuksen ajan."
        elif enforced():
            effect = ("Ylläpito-oikeutesi pysyvät poissa käytöstä, kunnes operatiivinen tiimi (OT) "
                      "vahvistaa niiden palauttamisen.")
        question = ("Pyysit säilyttämään vain osan ylläpito-oikeuksistasi. Tarkista alla oleva luettelo. "
                    "Jos tarvitset kaikki jäljellä olevat oikeudet, vahvista se lomakkeella. "
                    "Jos luettelo on yhä väärä, ilmoita siitä vastaamalla tähän viestiin.")
    body = (
        "Hei!\n\n"
        f"{question} {timing}\n\n"
        f"{intro}Vastaa lomakkeella ilman kirjautumista. Älä jaa linkkiä muille.\n"
        + (link or "[henkilökohtainen vastauslinkki]") + "\n\n"
        "Tarkistamme ylläpito-oikeudet puolen vuoden välein.\n\n"
        f"Tarkistettavat oikeudet\n{rights}\n\n"
        "Kerro lomakkeella, mitä oikeuksia tarvitset tai haluatko luopua niistä. "
        "Jos olet tilapäisesti poissa, kerro, milloin palaat.\n\n"
        f"{effect} Tiliäsi tai oikeuksiasi ei poisteta automaattisesti.\n\n"
        "Jos sinulla on kysyttävää, voit vastata tähän viestiin. Kirjaa varsinainen vastauksesi lomakkeella.\n\n"
        "Ystävällisin terveisin\nMielenosoitukset.fi:n ylläpito\n"
    )
    return subject, body


def holds_labels(doc: dict) -> list[str]:
    return list((doc.get(FIELD) or {}).get("holds") or [])


def _open_doc(db, account: str, now: datetime) -> dict:
    if not ObjectId.is_valid(account or ""):
        raise ContactError("invalid_request", 400)
    doc = db.users.find_one({"_id": ObjectId(account)})
    review = (doc or {}).get(FIELD) or {}
    if not doc or not review.get("required"):
        raise ContactError("not_found", 404)
    if doc.get("active") is False or not is_open(review, now) or not holds(db, doc):
        raise ContactError("not_open")
    return doc


def contact_preview(db, account: str, now: Optional[datetime] = None) -> dict:
    doc = _open_doc(db, account, now or utcnow())
    subject, body = contact_message(doc, now=now, labels=holds(db, doc))
    return {"subject": subject, "body": body}


def contact_send(db, account: str, by: str, now: Optional[datetime] = None) -> dict:
    """Queue one mail to the holder and record it. Off unless ACCESS_REVIEW_CONTACT_ENABLED."""
    if not _mail_enabled():
        raise ContactError("disabled")
    now = now or utcnow()
    doc = _open_doc(db, account, now)
    if str(doc["_id"]) in protected_ids() or doc.get("active") is False:
        raise ContactError("not_open")
    if contact_view(doc[FIELD]):
        raise ContactError("already_contacted")
    if not doc.get("email"):
        raise ContactError("no_address", 422)
    if not _queue_reminder(db, doc, None, now, holds(db, doc), by=by):
        raise ContactError("already_contacted")
    return contact_view(db.users.find_one({"_id": doc["_id"]})[FIELD])


def contact_followup(db, account: str, by: str, now: Optional[datetime] = None) -> dict:
    """One more mail with the answer link, for a holder who was mailed before the link existed.

    Allow a single manual link also when a partial answer needs reconfirmation.
    """
    if not _mail_enabled():
        raise ContactError("disabled")
    now = now or utcnow()
    doc = _open_doc(db, account, now)
    if str(doc["_id"]) in protected_ids() or doc.get("active") is False:
        raise ContactError("not_open")
    review = doc[FIELD]
    contact = contact_view(review)
    if not contact:
        raise ContactError("not_contacted")
    if contact["reply"] and contact["situation"] != "partial":
        raise ContactError("already_answered")
    if review["contact"].get("followup_at"):
        raise ContactError("already_followed_up")
    if not doc.get("email"):
        raise ContactError("no_address", 422)
    if not _queue_reminder(db, doc, None, now, holds(db, doc), by=by, followup=True):
        raise ContactError("already_followed_up")
    return contact_view(db.users.find_one({"_id": doc["_id"]})[FIELD])


def contact_reply(db, account: str, reply: Optional[str], by: str, note: str = "", now: Optional[datetime] = None,
                  situation: str = "", roles: Optional[list] = None, until: str = "", via: str = "hand",
                  expected_round=None, expected_reply_at=None, hand_deadline=None) -> dict:
    """Record the holder's answer by hand. Works without a sent mail (they may have been asked in person).

    Give a `situation` (preferred) or just a coarse `reply`; the coarse reply follows from the situation.
    "partial" needs the roles kept, "inactive" the date they are away until (YYYY-MM-DD).
    """
    roles = list(roles or [])
    if situation:
        if situation not in SITUATIONS or (reply and reply != SITUATIONS[situation][0]):
            raise ContactError("invalid_request", 400)
        reply = SITUATIONS[situation][0]
    if reply not in REPLIES or not isinstance(note, str) or len(note) > 500 or not isinstance(until, str):
        raise ContactError("invalid_request", 400)
    if (any(not isinstance(r, str) or not r or len(r) > 80 or any(c in r for c in "|,[]") for r in roles) or len(roles) > 10
            or (situation == "partial") != bool(roles)):
        raise ContactError("invalid_request", 400)
    if situation == "inactive":
        try:
            day = datetime.strptime(until, "%Y-%m-%d")
        except ValueError:
            raise ContactError("invalid_request", 400)
        if not utcnow() - timedelta(days=1) <= day <= utcnow() + timedelta(days=731):
            raise ContactError("invalid_request", 400)
    elif until:
        raise ContactError("invalid_request", 400)
    now = now or utcnow()
    doc = _open_doc(db, account, now)
    review = doc[FIELD]
    old = review.get("contact") if contact_view(review) else None
    if hand_deadline is not None and (hand_deadline != _iso(_deadline(review)) or answered(review)):
        raise ContactError("stale_reply")
    if expected_round is not None and (expected_round != _deadline(review)
                                       or expected_reply_at != (old or {}).get("reply_at")):
        raise ContactError("stale_reply")
    if via == "hand" and answered(review) and old.get("via") in ("login", "link"):
        raise ContactError("already_answered")
    if via == "hand" and _overdue(review, now) and (reply != "none" or answered(review)):
        raise ContactError("holder_required")
    if reply == "none" and answered(review):
        raise ContactError("already_answered")
    # Mongo stores milliseconds. A revised answer must get a different version
    # even if submitted in the same millisecond.
    previous = (old or {}).get("reply_at")
    version = max(now, previous + timedelta(milliseconds=1)) if previous else now
    contact = {"round": _deadline(review), "at": (old or {}).get("at") or now, "by": (old or {}).get("by") or by,
               "reply": reply, "situation": situation, "roles": roles, "until": until,
               "reply_at": version, "note": note.strip(), "via": via, "followup_at": (old or {}).get("followup_at")}
    if reply != "none":
        contact["first_answer_at"] = (old.get("first_answer_at") or old["reply_at"]) if answered(review) else now
    changed = db.users.update_one(
        {"_id": doc["_id"], f"{FIELD}.required": True, f"{FIELD}.deadline": review["deadline"],
         f"{FIELD}.contact": review.get("contact")}, {"$set": {f"{FIELD}.contact": contact}})
    if not changed.matched_count:
        raise ContactError("stale_reply")
    return contact_view({"deadline": contact["round"], "contact": contact})
