"""One-time job and command: refresh cancelled demonstrations in the public read cache.

    python -m mielenosoitukset_fi.scripts.touch_cancelled_demos --dry-run

The Go public read cache is versioned on ``updated_at``. Until 30.11.2026 a
cancellation, a cancellation request and a restore did not change
``updated_at``, so the public page kept showing the old state. The code now
sets it, but demonstrations already changed that way stay stale until their
next edit.

This job sets ``updated_at`` to now on every demonstration whose last
cancellation event (cancelled_at, cancellation_requested_at, restored_at) is
newer than its ``updated_at``, or that has none. Nothing else changes. Each
write is one update and goes through the audit trail under the job's name; the
ids and the count are also written to one ``admin_logs`` row and a marker in
``maintenance_markers``, after which the job does nothing. ``--dry-run`` only
counts. Set ``TOUCH_CANCELLED_DEMOS_DISABLED=1`` to stop it.
"""
import argparse
import json
import os
from datetime import datetime, timezone

from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils.logger import logger

MARKER_ID = "touch_cancelled_demos_2026_11_30"
EVENT_FIELDS = ("cancelled_at", "cancellation_requested_at", "restored_at")


def is_disabled():
    return os.environ.get("TOUCH_CANCELLED_DEMOS_DISABLED", "").strip().lower() in {"1", "true", "yes"}


def _naive_utc(value):
    if not isinstance(value, datetime):
        return None
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def stale_ids(db):
    """Ids of demonstrations whose newest cancellation event is newer than updated_at."""
    projection = {"updated_at": 1, **{field: 1 for field in EVENT_FIELDS}}
    query = {"$or": [{field: {"$exists": True}} for field in EVENT_FIELDS]}
    out = []
    for demo in db.demonstrations.find(query, projection):
        events = [t for t in (_naive_utc(demo.get(f)) for f in EVENT_FIELDS) if t]
        if not events:
            continue
        updated = _naive_utc(demo.get("updated_at"))
        if updated is None or max(events) > updated:
            out.append(demo["_id"])
    return out


def touch(db, dry_run=False):
    ids = stale_ids(db)
    if dry_run:
        return {"dry_run": True, "stale": len(ids)}
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    touched = 0
    for demo_id in ids:
        touched += db.demonstrations.update_one({"_id": demo_id}, {"$set": {"updated_at": now}}).modified_count
    return {"stale": len(ids), "touched": touched, "ids": [str(i) for i in ids]}


def main(db=None, dry_run=False):
    db = db if db is not None else DatabaseManager().get_instance().get_db()
    if dry_run:
        return touch(db, dry_run=True)
    if is_disabled():
        return {"disabled": True}
    if db.maintenance_markers.find_one({"_id": MARKER_ID}):
        return {"already_done": True}
    result = touch(db)
    finished_at = datetime.now(timezone.utc)
    db.maintenance_markers.update_one(
        {"_id": MARKER_ID}, {"$setOnInsert": {**result, "finished_at": finished_at}}, upsert=True)
    db.admin_logs.insert_one({
        "event": "touch_cancelled_demos",
        "message": "Refreshed updated_at on demonstrations whose cancellation state changed without it.",
        "details": result, "timestamp": finished_at.replace(tzinfo=None), "actor": {"username": "system"},
    })
    logger.info("Touched cancelled demonstrations: %s", {k: v for k, v in result.items() if k != "ids"})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="count only, change nothing")
    print(json.dumps(main(dry_run=parser.parse_args().dry_run), default=str))
