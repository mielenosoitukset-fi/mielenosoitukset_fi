"""Access review mail. Only the test Mongo queue is used, never a real sender."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

from bson import ObjectId
import pytest

from mielenosoitukset_fi.utils import access_review as ar


@pytest.fixture
def holder(app, db):
    db.users.delete_many({})
    db.email_queue.delete_many({})
    app.config.update(ACCESS_REVIEW_CONTACT_ENABLED=True, ACCESS_REVIEW_ENFORCE=True,
                      ACCESS_REVIEW_REPLY_TO="review@example.test", ACCESS_REVIEW_REPLY_BASE="https://example.test")
    uid = ObjectId()
    db.users.insert_one({"_id": uid, "username": "synthetic", "email": "holder@example.test",
                         "role": "city_admin", "active": True, ar.FIELD: {
                             "required": True, "deadline": ar.DEADLINE, "holds": ["Vanhentunut nimike"]}})
    return uid


def _send(db, days):
    # Midday in Helsinki, counting calendar days backwards from the deadline.
    return ar.send_reminders(db, ar.DEADLINE - timedelta(days=days) + timedelta(hours=12), dry_run=False)["queued"]


def test_invitation_preview_calendar_and_delivery_receipt(app, db, holder, monkeypatch):
    from mielenosoitukset_fi.emailer.EmailSender import EmailSender

    with app.app_context():
        now = ar.DEADLINE - timedelta(days=45)
        assert _send(db, 46) == 0
        assert ar.send_reminders(db, now)["due"] == 1
        preview = ar.contact_preview(db, str(holder), now)
        assert "31.12.2026" in preview["body"] and "pysyvät käytössä" in preview["body"]
        assert "/ylla-vastaus/" not in preview["body"] and "@" not in preview["body"]
        assert "Vanhentunut nimike" not in preview["body"] and "Kaupunkiylläpitäjä" in preview["body"]
        assert "contact" not in db.users.find_one({"_id": holder})[ar.FIELD]
        assert not db.email_queue.find_one({})
        assert _send(db, 45) == 1
        mail = db.email_queue.find_one({})
        assert mail["recipients"] == ["holder@example.test"]
        assert mail["extra_headers"] == {"Reply-To": "review@example.test"}
        assert "https://example.test/ylla-vastaus/" in mail["body"]
        assert "Kaupunkiylläpitäjä" in mail["body"] and "OT" in mail["body"]
        token = mail["body"].split("/ylla-vastaus/")[1].split()[0]
        assert ar.reply_doc(db, token, now)["_id"] == holder
        # Exercise the actual claim and completion paths without calling SMTP.
        worker = EmailSender(SimpleNamespace(ENABLE_EMAIL_WORKER=False))
        delivered = []
        monkeypatch.setattr(worker, "send_email", lambda job, **kwargs: delivered.append(job))
        assert worker._process_claimed_job(worker._claim_next_job())
        assert len(delivered) == 1 and delivered[0].extra_headers == mail["extra_headers"]
        assert not db.email_queue.find_one({})
        assert _send(db, 45) == _send(db, 44) == 0
        with pytest.raises(ar.ContactError, match="already_contacted"):
            ar.contact_send(db, str(holder), "operator", now)
        for day in (30, 14, 7, 3, 1, 0, -7, -14):
            assert _send(db, day) == 1
            assert _send(db, day) == 0
            mail = db.email_queue.find_one({})
            assert ("poissa käytöstä" in mail["body"]) == (day <= 0)
            assert "ei poisteta automaattisesti" in mail["body"]
            assert "seuraavan kirjautumisen yhteydessä" in mail["body"]
            db.email_queue.delete_many({})


@pytest.mark.parametrize("reply", ["keep", "drop"])
def test_missed_days_catch_up_once_and_stop_on_answer(app, db, holder, reply):
    with app.app_context():
        assert _send(db, 10) == 1
        assert _send(db, 9) == 0
        assert _send(db, -9) == 1
        assert _send(db, -10) == 0
        ar.contact_reply(db, str(holder), "none", "operator", situation="unreachable",
                         now=ar.DEADLINE + timedelta(days=10))
        assert _send(db, -14) == 1
        ar.contact_reply(db, str(holder), reply, "holder", via="link", now=ar.DEADLINE + timedelta(days=15))
        assert _send(db, -21) == _send(db, -365) == 0
        assert db.email_queue.count_documents({}) == 3
        # A previous answer must not suppress the next round's invitation.
        next_due = ar.next_round(ar.DEADLINE)
        db.users.update_one({"_id": holder}, {"$set": {"access_review.deadline": next_due}})
        assert ar.send_reminders(db, next_due - timedelta(days=45), dry_run=False)["queued"] == 1


def test_protected_disabled_missing_address_and_lost_rights(app, db, holder):
    with app.app_context():
        for key, value in (("ACCESS_REVIEW_CONTACT_ENABLED", False), ("SECRET_KEY", ""),
                           ("SECRET_KEY", "secret_key"), ("ACCESS_REVIEW_PROTECTED", str(holder)),
                           ("OVERRIDE_OLIVIA_USER_ID", str(holder))):
            old = app.config.get(key)
            app.config[key] = value
            assert _send(db, 14) == 0
            app.config[key] = old
        for field, value in (("active", False), ("role", "user"), ("email", "")):
            old = db.users.find_one_and_update({"_id": holder}, {"$set": {field: value}})
            assert _send(db, 14) == 0
            db.users.update_one({"_id": holder}, {"$set": {field: old[field]}})
        app.config["ACCESS_REVIEW_ENFORCE"] = False
        assert _send(db, -1) == 1
        body = db.email_queue.find_one({})["body"]
        assert "ei tällä hetkellä keskeytä" in body and "poissa käytöstä" not in body


def test_queue_failure_releases_claim_and_racing_runs_send_once(app, db, holder, monkeypatch):
    def offline(*args, **kwargs):
        raise RuntimeError("offline")

    with app.app_context(), monkeypatch.context() as patch:
        failing = SimpleNamespace(users=db.users, email_queue=SimpleNamespace(update_one=offline))
        patch.setattr(ar, "holds", lambda *_: ["Kaupunkiylläpitäjä"])
        with pytest.raises(RuntimeError, match="offline"):
            _send(failing, 14)
    assert "contact" not in db.users.find_one({"_id": holder})[ar.FIELD]

    def run(_):
        with app.app_context():
            return _send(db, 14)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(run, range(2))) == 1
    assert db.email_queue.count_documents({}) == 1


def test_scheduler_uses_app_configuration_and_requires_both_flags(app, db, holder, monkeypatch):
    from mielenosoitukset_fi.background_jobs.manager import BackgroundJobManager
    from mielenosoitukset_fi.background_jobs.labels import LABELS

    assert "access_review_reminders" in LABELS
    manager = BackgroundJobManager(app)
    monkeypatch.setattr(ar, "utcnow", lambda: ar.DEADLINE - timedelta(days=30))
    for auto, manual in ((False, True), (True, False), (True, True)):
        app.config.update(ACCESS_REVIEW_REMINDERS_ENABLED=auto, ACCESS_REVIEW_CONTACT_ENABLED=manual)
        manager._execute_job("access_review_reminders")
        assert db.email_queue.count_documents({}) == int(auto and manual)
    assert db.email_queue.find_one({})["extra_headers"]["Reply-To"] == "review@example.test"


def test_manual_invitation_shares_slot_and_followup_obeys_protection(app, db, holder):
    with app.app_context():
        now = ar.DEADLINE - timedelta(days=14)
        ar.contact_send(db, str(holder), "operator", now)
        mail = db.email_queue.find_one({})
        assert "Kaupunkiylläpitäjä" in mail["body"] and "Vanhentunut nimike" not in mail["body"]
        assert _send(db, 14) == 0
        app.config["ACCESS_REVIEW_PROTECTED"] = [str(holder)]
        with pytest.raises(ar.ContactError, match="not_open"):
            ar.contact_followup(db, str(holder), "operator", now)
        assert not db.users.find_one({"_id": holder})[ar.FIELD]["contact"].get("followup_at")
        app.config["ACCESS_REVIEW_PROTECTED"] = []
        ar.contact_followup(db, str(holder), "operator", ar.DEADLINE - timedelta(days=7))
        assert _send(db, 7) == 0
        assert _send(db, 3) == 1
        assert db.email_queue.count_documents({}) == 3


def test_cli_reads_web_settings_and_never_prints_link(db, holder, monkeypatch, capsys):
    import json
    from config import Config
    from scripts import access_review as cli

    monkeypatch.setattr(ar, "utcnow", lambda: ar.DEADLINE - timedelta(days=45))
    monkeypatch.setattr(Config, "ACCESS_REVIEW_CONTACT_ENABLED", True)
    monkeypatch.setattr(Config, "ACCESS_REVIEW_REPLY_TO", "ops@example.test")
    monkeypatch.setattr(Config, "ACCESS_REVIEW_REPLY_BASE", "https://example.test")
    monkeypatch.setattr(cli.sys, "argv", ["access_review.py", "remind"])
    cli.main()
    output = capsys.readouterr().out
    assert json.loads(output)["due"] == 1
    assert not db.email_queue.find_one({})
    monkeypatch.setattr(cli.sys, "argv", ["access_review.py", "remind", "--send"])
    cli.main()
    output = capsys.readouterr().out
    assert json.loads(output)["queued"] == 1
    assert "@" not in output and "/ylla-vastaus/" not in output
    mail = db.email_queue.find_one({})
    assert mail["extra_headers"] == {"Reply-To": "ops@example.test"}
    assert "https://example.test/ylla-vastaus/" in mail["body"]


def test_late_partial_followup_does_not_repeat_sign_in_requirement(app, db, holder):
    with app.app_context():
        now = ar.DEADLINE + timedelta(days=1)
        ar.contact_reply(db, str(holder), "keep", "holder", now=now,
                         via="login", situation="partial", roles=["city_admin"])
        doc = db.users.find_one({"_id": holder})
        assert not ar.needs_reply(doc, now)
        _, body = ar.contact_message(doc, now=now, followup=True)
        assert "Aiempi vastauksesi on tallessa" in body
        assert "operatiivinen tiimi (OT)" in body
        assert "kirjautumisen yhteydessä" not in body
