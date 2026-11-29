"""Background job and command: retention for personal data in logs (#596).

    python -m mielenosoitukset_fi.scripts.purge_personal_logs --dry-run

Maintainer decision (24.11.2026), see issue #596:

- ``login_logs`` and ``malicious_reports`` are security logs and are kept for good
  (Olivia, 29.11.2026). After 12 months the rows are pseudonymised instead of
  deleted: the IP address is cut to its network (IPv4 /24, IPv6 /48) and gets a
  keyed token (``ip_token``), an email gets ``<field>_token`` and is removed, the
  User-Agent is removed, and ``anonymized_at`` is set. Equal IPs/emails give equal
  tokens across collections (see ``utils/pseudonym.py``); without the key the
  job leaves these rows untouched.
  Rows of a user who is the subject of an open security case stay untouched.
- ``demo_submission_errors``: the form snapshot is removed after 30 days and the
  whole row is deleted after 90 days.
- ``demo_reminders``: IP and User-Agent are removed after 90 days. The address
  stays until the person unsubscribes, at most 24 months.
- ``reports`` (error reports from the public form, with IP and reporter email):
  pseudonymised after 12 months like the security logs; the row and text stay.
- Deleted recurring demonstrations keep a snapshot in ``admin_logs`` and
  ``super_audit_logs`` (``delete_recu_demo``) so they can be restored by hand. After
  12 months the contact data inside the snapshot (any ``*email*`` value, which gets a
  ``<field>_token`` like the logs above, and any phone number) is pseudonymised; the
  rest of the snapshot and the row stay.
- ``password_changes``: the visit rows of reset links (IP, User-Agent, email)
  are deleted after 30 days. Rows of completed password changes stay.

Audit logs and kept records of deleted accounts follow their own retention
(``AUDIT_RETENTION_DAYS``, ``ERASURE_RETENTION_DAYS``). Does nothing unless
``PERSONAL_LOG_RETENTION_ENABLED`` is set to 0/false/no/off (it is on by default);
``--dry-run`` only counts. The pseudonymise rules also need the key described in
``utils/pseudonym.py`` and do nothing without it.
"""
import argparse
import ipaddress
import json
import os
from datetime import datetime, timedelta, timezone

from pymongo import UpdateOne

from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils import pseudonym
from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.security_cases import TERMINAL

DAY = timedelta(days=1)

# (collection, date field, days, fields to unset, extra query). Nothing here deletes a
# row any more (Olivia, 29.11.2026): rows are pseudonymised (PSEUDONYMISE below) or
# only lose a free-form field.
RULES = (
    ("demo_submission_errors", "created_at", 30, ("form_snapshot",), None),
)

# Records kept for good, pseudonymised after the period (needs the key in
# utils.pseudonym; without it the rule does nothing):
# (collection, date field, days, fields removed, {raw field: kind} replaced by "<field>_token"[, extra query])
PSEUDONYMISE = (
    ("login_logs", "timestamp", 365, ("user_agent",), {"ip": "ip"}),
    ("malicious_reports", "reported_at", 365, ("user_agent",), {"ip": "ip", "user_email": "email"}),
    ("reports", "date", 365, (), {"ip": "ip", "reporter_email": "email"}),
    ("demo_submission_errors", "created_at", 90, ("user_agent",), {"ip": "ip"}),
    ("demo_reminders", "created_at", 90, ("user_agent",), {"user_ip": "ip"}),
    ("password_changes", "datetime", 30, ("user_agent", "token_hash"), {"ip": "ip", "email": "email"},
     {"visit": True, "changed": {"$ne": True}}),
)


# Audit rows that hold a snapshot of a hard-deleted record, so it can be restored by
# hand: (collection, date field, event field, event value, path of the snapshot).
SNAPSHOT_RULES = (
    ("admin_logs", "timestamp", "event", "delete_recu_demo", "snapshot"),
    ("super_audit_logs", "timestamp", "event", "admin:delete_recu_demo", "payload.snapshot"),
)
SNAPSHOT_DAYS = 365
_PHONE_HINTS = ("phone", "puhelin")


def scrub_contacts(value):
    """Copy of ``value`` where emails are replaced by tokens and phone numbers dropped."""
    if isinstance(value, list):
        return [scrub_contacts(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        name = str(key).lower()
        if any(hint in name for hint in _PHONE_HINTS) and isinstance(item, (str, int)):
            continue
        if "email" in name and isinstance(item, str):
            tok = pseudonym.token("email", item) if item.strip() else None
            if tok:
                result[f"{key}_token"] = tok
            continue
        result[key] = scrub_contacts(item)
    return result


def _pseudonymise_snapshots(db, collection, date_field, event_field, event, path, now, dry_run):
    query = {event_field: event, date_field: {"$lt": now - SNAPSHOT_DAYS * DAY}, "anonymized_at": {"$exists": False}}
    cursor = db[collection].find(query, {path: 1})
    if dry_run:
        return sum(1 for _ in cursor)
    done = 0
    for doc in cursor:
        node = doc
        for part in path.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        update = {"anonymized_at": now}
        if node is not None:
            update[path] = scrub_contacts(node)
        done += db[collection].update_one({"_id": doc["_id"], "anonymized_at": {"$exists": False}}, {"$set": update}).modified_count
    return done


def truncate_ip(value):
    """Cut an IP address to its network; anything unparseable is dropped (None)."""
    try:
        addr = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return None
    prefix = 24 if addr.version == 4 else 48
    return str(ipaddress.ip_network(f"{addr}/{prefix}", strict=False).network_address) + f"/{prefix}"


def _pseudonymise(db, collection, query, drop, tokens, now, dry_run):
    cursor = db[collection].find(query, {field: 1 for field in tokens})
    if dry_run:
        return sum(1 for _ in cursor)
    done, ops = 0, []
    for doc in cursor:
        update = {"$set": {"anonymized_at": now}, "$unset": {field: "" for field in drop}}
        for field, kind in tokens.items():
            raw = doc.get(field)
            if raw in (None, ""):
                continue
            tok = pseudonym.token(kind, raw)
            if tok:
                update["$set"][f"{field}_token"] = tok
            if kind == "ip":
                network = truncate_ip(raw)
                if network:
                    update["$set"][field] = network
                else:
                    update["$unset"][field] = ""
            else:
                update["$unset"][field] = ""
        ops.append(UpdateOne({"_id": doc["_id"], "anonymized_at": {"$exists": False}}, update))
        if len(ops) >= 500:
            done += db[collection].bulk_write(ops, ordered=False).modified_count
            ops = []
    if ops:
        done += db[collection].bulk_write(ops, ordered=False).modified_count
    return done


def _protected_user_ids(db):
    """Users who are the subject of an open security case keep their login rows."""
    ids = set()
    for case in db.security_cases.find({"status": {"$nin": list(TERMINAL)}}, {"target_id": 1, "user_id": 1}):
        for key in ("target_id", "user_id"):
            if case.get(key) is not None:
                ids.add(case[key])
    return ids


def purge(db, now=None, dry_run=False):
    """Apply every rule. Returns a count per rule, named collection:days."""
    now = now or datetime.now(timezone.utc)
    protected = _protected_user_ids(db)
    result = {}
    for collection, date_field, days, fields, extra in RULES:
        query = {date_field: {"$lt": now - days * DAY}, **(extra or {})}
        if fields:
            query["$or"] = [{field: {"$exists": True}} for field in fields]
        if collection == "login_logs" and protected:
            query["user_id"] = {"$nin": list(protected)}
        key = f"{collection}:{days}"
        if dry_run:
            result[key] = db[collection].count_documents(query)
        elif fields:
            result[key] = db[collection].update_many(query, {"$unset": {field: "" for field in fields}}).modified_count
        else:
            result[key] = db[collection].delete_many(query).deleted_count
    key_ready = pseudonym.available()
    for collection, date_field, days, drop, tokens, *more in PSEUDONYMISE:
        query = {date_field: {"$lt": now - days * DAY}, "anonymized_at": {"$exists": False}, **(more[0] if more else {})}
        if collection == "login_logs" and protected:
            query["user_id"] = {"$nin": list(protected)}
        name = f"{collection}:{days}:pseudonymise"
        # Without the key nothing is touched, so no raw value is lost or half-handled.
        result[name] = _pseudonymise(db, collection, query, drop, tokens, now, dry_run) if key_ready else 0
    for collection, date_field, event_field, event, path in SNAPSHOT_RULES:
        name = f"{collection}:{SNAPSHOT_DAYS}:snapshot"
        result[name] = _pseudonymise_snapshots(db, collection, date_field, event_field, event, path, now, dry_run) if key_ready else 0
    return {"dry_run": dry_run, "counts": result, "protected_users": len(protected), "pseudonym_key": key_ready}


def is_enabled():
    """On by default (Olivia, 29.11.2026); ``PERSONAL_LOG_RETENTION_ENABLED=0`` switches it off."""
    return os.environ.get("PERSONAL_LOG_RETENTION_ENABLED", "").strip().lower() not in {"0", "false", "no", "off"}


def main(db=None, dry_run=False):
    if not dry_run and not is_enabled():
        return {"enabled": False, "changed": 0}
    db = db if db is not None else DatabaseManager().get_instance().get_db()
    result = purge(db, dry_run=dry_run)
    if not dry_run and any(result["counts"].values()):
        logger.info("Personal log retention: %s", result["counts"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="count only, change nothing")
    print(json.dumps(main(dry_run=parser.parse_args().dry_run), default=str))
