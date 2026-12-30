"""Bark pushes for city admin applications and overdue moderation reviews."""
from datetime import timedelta

from bson import ObjectId

from mielenosoitukset_fi.utils import admin_alerts
from mielenosoitukset_fi.utils.time_utils import utcnow

KEY = "AbCdEfGhIjKlMn"


class Recorder:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, *args):
        if self.fail:
            raise RuntimeError("down")
        self.calls.append(args)


def _optin(db, user_id):
    db.users.update_one({"_id": user_id}, {"$set": {"bark_key": KEY, "bark_case_alerts": True}})
    return db.users.find_one({"_id": user_id})


def _review(db, now, **extra):
    row = {"_id": ObjectId(), "demo_id": ObjectId(), "decision_id": ObjectId(), "status": "open", "stage": "review",
           "due_target": now - timedelta(hours=1), "due_max": now + timedelta(days=3)}
    row.update(extra)
    db.moderation_reviews.insert_one(row)
    return row


def test_push_event_is_opt_in_once_and_capped(db, seeded_data):
    now = utcnow()
    sender = Recorder()
    plain = db.users.find_one({"_id": seeded_data["admin_id"]})
    assert admin_alerts.push_event(db, plain, "e1", "t", "b", "u", "active", sender=sender, now=now) is False
    doc = _optin(db, seeded_data["admin_id"])
    assert admin_alerts.push_event(db, doc, "e1", "t", "b", "u", "active", sender=sender, now=now) is True
    assert admin_alerts.push_event(db, doc, "e1", "t", "b", "u", "active", sender=sender, now=now) is False
    for number in range(admin_alerts.HOURLY_CAP):
        admin_alerts.push_event(db, doc, f"cap{number}", "t", "b", "u", "active", sender=sender, now=now)
    assert len(sender.calls) == admin_alerts.HOURLY_CAP
    assert admin_alerts.push_event(db, doc, "late", "t", "b", "u", "active", sender=sender, now=now) is False


def test_failed_push_is_claimed_and_not_retried(db, seeded_data):
    doc = _optin(db, seeded_data["admin_id"])
    now = utcnow()
    assert admin_alerts.push_event(db, doc, "e2", "t", "b", "u", "active", sender=Recorder(fail=True), now=now) is False
    row = db[admin_alerts.EVENTS].find_one({"event": "e2"})
    assert row["ok"] is False
    assert admin_alerts.push_event(db, doc, "e2", "t", "b", "u", "active", sender=Recorder(), now=now) is False


def test_overdue_review_alerts_target_then_limit_without_personal_data(db, seeded_data):
    _optin(db, seeded_data["admin_id"])
    now = utcnow()
    row = _review(db, now)
    sender = Recorder()
    assert admin_alerts.deliver_review_alerts(db, now=now, sender=sender) == 1
    assert sender.calls[0][4] == "active" and str(row["demo_id"]) in sender.calls[0][3]
    # Rerun is silent; passing the limit sends one time-sensitive push.
    assert admin_alerts.deliver_review_alerts(db, now=now, sender=sender) == 0
    db.moderation_reviews.update_one({"_id": row["_id"]}, {"$set": {"due_max": now - timedelta(hours=1)}})
    assert admin_alerts.deliver_review_alerts(db, now=now, sender=sender) == 1
    assert sender.calls[1][4] == "timeSensitive"
    # Closed or not yet due reviews are ignored.
    _review(db, now, status="confirmed")
    _review(db, now, due_target=now + timedelta(days=1))
    assert admin_alerts.deliver_review_alerts(db, now=now, sender=sender) == 0


def test_application_alerts_reach_opted_in_admins_once(db, seeded_data):
    _optin(db, seeded_data["admin_id"])
    now = utcnow()
    case_id = ObjectId()
    db.cases.insert_one({"_id": case_id, "type": "city_admin_application", "running_num": 880001,
                         "created_at": now, "meta": {"city_keys": ["helsinki"]}})
    old = ObjectId()
    db.cases.insert_one({"_id": old, "type": "city_admin_application", "running_num": 880002,
                         "created_at": now - timedelta(days=30), "meta": {}})
    sender = Recorder()
    assert admin_alerts.deliver_application_alerts(db, now=now, sender=sender) == 1
    assert "880001" in sender.calls[0][2] and str(case_id) in sender.calls[0][3]
    assert admin_alerts.deliver_application_alerts(db, now=now, sender=sender) == 0


def test_job_is_registered_and_respects_switch(db, seeded_data):
    from mielenosoitukset_fi.background_jobs.definitions import JOB_DEFINITION_MAP
    from mielenosoitukset_fi.scripts import deliver_admin_alerts

    assert JOB_DEFINITION_MAP["deliver_admin_alerts"].func is deliver_admin_alerts.main
    assert deliver_admin_alerts.main(db, environ={"BARK_CASE_ALERTS_ENABLED": "0"}) == {"applications": 0, "reviews": 0}
