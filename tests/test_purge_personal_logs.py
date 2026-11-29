"""Retention for personal data in logs (#596): deletes and unsets only what is old enough."""

from datetime import datetime, timedelta, timezone

from bson import ObjectId

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
MARK = {"seeded_by": "personal-log-test"}
PEPPER = "test-pepper-" + "x" * 32


import pytest


@pytest.fixture(autouse=True)
def _pepper(monkeypatch):
    monkeypatch.setenv("PSEUDONYM_PEPPER", PEPPER)
COLLECTIONS = ("login_logs", "malicious_reports", "demo_submission_errors", "demo_reminders", "security_cases")


def _days(n):
    return NOW - timedelta(days=n)


def _cleanup(db):
    for name in COLLECTIONS:
        db[name].delete_many(MARK)


def _seed(db, protected_id):
    _cleanup(db)
    db.login_logs.insert_many([
        {**MARK, "n": "old", "user_id": ObjectId(), "timestamp": _days(366), "ip": "1.2.3.4"},
        {**MARK, "n": "fresh", "user_id": ObjectId(), "timestamp": _days(364), "ip": "1.2.3.4"},
        {**MARK, "n": "protected", "user_id": protected_id, "timestamp": _days(400), "ip": "1.2.3.4"},
    ])
    db.malicious_reports.insert_many([
        {**MARK, "n": "old", "reported_at": _days(366), "ip": "1.2.3.4"},
        {**MARK, "n": "fresh", "reported_at": _days(364), "ip": "1.2.3.4"},
    ])
    db.demo_submission_errors.insert_many([
        {**MARK, "n": "gone", "created_at": _days(91), "ip": "5.6.7.8", "user_agent": "UA", "form_snapshot": {"email": "a@example.test"}},
        {**MARK, "n": "scrubbed", "created_at": _days(40), "form_snapshot": {"email": "a@example.test"}, "error_code": "x"},
        {**MARK, "n": "fresh", "created_at": _days(10), "form_snapshot": {"email": "a@example.test"}},
    ])
    db.demo_reminders.insert_many([
        {**MARK, "n": "old", "created_at": _days(91), "user_email": "a@example.test", "user_ip": "1.2.3.4", "user_agent": "UA"},
        {**MARK, "n": "fresh", "created_at": _days(89), "user_email": "a@example.test", "user_ip": "1.2.3.4", "user_agent": "UA"},
    ])
    db.security_cases.insert_one({**MARK, "status": "suspended", "target_id": protected_id})


def test_purge_deletes_and_unsets_only_old_data(db):
    from mielenosoitukset_fi.scripts import purge_personal_logs as purge

    protected_id = ObjectId()
    _seed(db, protected_id)
    try:
        dry = purge.purge(db, now=NOW, dry_run=True)
        assert dry["counts"]["login_logs:365:pseudonymise"] >= 1
        assert db.login_logs.count_documents(MARK) == 3

        purge.purge(db, now=NOW)
        names = lambda coll: {d["n"] for d in db[coll].find(MARK)}
        assert names("login_logs") == {"old", "fresh", "protected"}
        assert names("malicious_reports") == {"old", "fresh"}
        old = db.login_logs.find_one({"n": "old", **MARK})
        assert old["ip"] == "1.2.3.0/24" and "anonymized_at" in old
        from mielenosoitukset_fi.utils import pseudonym
        assert old["ip_token"] == pseudonym.token("ip", "1.2.3.4") and old["ip_token"].startswith("ps1:")
        assert "ip_token" not in db.login_logs.find_one({"n": "fresh", **MARK})
        assert db.login_logs.find_one({"n": "fresh", **MARK})["ip"] == "1.2.3.4"
        assert db.login_logs.find_one({"n": "protected", **MARK})["ip"] == "1.2.3.4"
        assert names("demo_submission_errors") == {"gone", "scrubbed", "fresh"}  # nothing is deleted
        gone = db.demo_submission_errors.find_one({"n": "gone", **MARK})
        assert "form_snapshot" not in gone and "user_agent" not in gone
        assert gone["ip"] == "5.6.7.0/24" and gone["ip_token"].startswith("ps1:")
        scrubbed = db.demo_submission_errors.find_one({"n": "scrubbed", **MARK})
        assert "form_snapshot" not in scrubbed and scrubbed["error_code"] == "x"
        assert "form_snapshot" in db.demo_submission_errors.find_one({"n": "fresh", **MARK})

        old = db.demo_reminders.find_one({"n": "old", **MARK})
        assert "user_agent" not in old and old["user_email"] == "a@example.test"
        assert old["user_ip"] == "1.2.3.0/24" and old["user_ip_token"].startswith("ps1:")
        assert db.demo_reminders.find_one({"n": "fresh", **MARK})["user_ip"] == "1.2.3.4"
    finally:
        _cleanup(db)


def test_truncate_ip():
    from mielenosoitukset_fi.scripts.purge_personal_logs import truncate_ip

    assert truncate_ip("1.2.3.4") == "1.2.3.0/24"
    assert truncate_ip("2001:db8:1:2:3:4:5:6") == "2001:db8:1::/48"
    assert truncate_ip("junk") is None


def test_closed_security_case_does_not_protect_login_rows(db):
    from mielenosoitukset_fi.scripts import purge_personal_logs as purge

    user_id = ObjectId()
    _cleanup(db)
    db.login_logs.insert_one({**MARK, "n": "old", "user_id": user_id, "timestamp": _days(400), "ip": "1.2.3.4"})
    db.security_cases.insert_one({**MARK, "status": "restored", "target_id": user_id})
    try:
        purge.purge(db, now=NOW)
        assert db.login_logs.find_one(MARK)["ip"] == "1.2.3.0/24"
    finally:
        _cleanup(db)


def test_scheduled_run_is_on_by_default_and_off_when_disabled(db, monkeypatch):
    from mielenosoitukset_fi.scripts import purge_personal_logs as purge

    monkeypatch.setenv("PERSONAL_LOG_RETENTION_ENABLED", "0")
    assert purge.main(db=db) == {"enabled": False, "changed": 0}
    monkeypatch.delenv("PERSONAL_LOG_RETENTION_ENABLED", raising=False)
    assert purge.is_enabled() is True
    assert purge.main(db=db, dry_run=True)["dry_run"] is True


def test_purge_job_is_registered():
    from mielenosoitukset_fi.background_jobs.definitions import JOB_DEFINITION_MAP

    assert "purge_personal_logs" in JOB_DEFINITION_MAP


def test_reports_reminder_cap_and_reset_visits(db):
    from mielenosoitukset_fi.scripts import purge_personal_logs as purge

    for name in ("reports", "demo_reminders", "password_changes"):
        db[name].delete_many(MARK)
    db.reports.insert_many([
        {**MARK, "n": "old", "date": _days(366), "ip": "1.2.3.4", "reporter_email": "a@example.test"},
        {**MARK, "n": "fresh", "date": _days(364), "ip": "1.2.3.4"},
    ])
    db.demo_reminders.insert_many([
        {**MARK, "n": "capped", "created_at": _days(731), "user_email": "a@example.test"},
        {**MARK, "n": "kept", "created_at": _days(729), "user_email": "a@example.test"},
    ])
    db.password_changes.insert_many([
        {**MARK, "n": "old_visit", "datetime": _days(31), "visit": True, "changed": False, "ip": "1.2.3.4", "user_agent": "UA", "email": "a@example.test"},
        {**MARK, "n": "fresh_visit", "datetime": _days(29), "visit": True, "changed": False},
        {**MARK, "n": "old_change", "datetime": _days(400), "visit": True, "changed": True},
    ])
    try:
        purge.purge(db, now=NOW)
        names = lambda coll: {d["n"] for d in db[coll].find(MARK)}
        assert names("reports") == {"old", "fresh"}
        old_report = db.reports.find_one({"n": "old", **MARK})
        assert "reporter_email" not in old_report and old_report["reporter_email_token"].startswith("ps1:")
        assert old_report["ip"] == "1.2.3.0/24" and old_report["ip_token"].startswith("ps1:")
        assert names("demo_reminders") == {"capped", "kept"}  # no deletion; the 24-month cap is off
        assert names("password_changes") == {"old_visit", "fresh_visit", "old_change"}
        visit = db.password_changes.find_one({"n": "old_visit", **MARK})
        assert visit["ip"] == "1.2.3.0/24" and visit["ip_token"].startswith("ps1:") and "user_agent" not in visit
        assert "ip_token" not in db.password_changes.find_one({"n": "old_change", **MARK})
    finally:
        for name in ("reports", "demo_reminders", "password_changes"):
            db[name].delete_many(MARK)


def test_without_the_key_nothing_is_pseudonymised(db, monkeypatch):
    from mielenosoitukset_fi.scripts import purge_personal_logs as purge

    monkeypatch.delenv("PSEUDONYM_PEPPER", raising=False)
    monkeypatch.setenv("PSEUDONYM_PEPPER_FILE", "/nonexistent/pepper")
    _seed(db, ObjectId())
    try:
        result = purge.purge(db, now=NOW)
        assert result["pseudonym_key"] is False
        assert db.login_logs.find_one({"n": "old", **MARK})["ip"] == "1.2.3.4"
        assert "anonymized_at" not in db.login_logs.find_one({"n": "old", **MARK})
    finally:
        _cleanup(db)


def test_same_ip_and_email_give_same_token_and_differ_by_kind():
    from mielenosoitukset_fi.utils import pseudonym

    assert pseudonym.token("ip", "1.2.3.4") == pseudonym.token("ip", " 1.2.3.4 ")
    assert pseudonym.token("email", "A@Example.test") == pseudonym.token("email", "a@example.test")
    assert pseudonym.token("ip", "1.2.3.4") != pseudonym.token("ip", "1.2.3.5")
    assert pseudonym.token("ip", "junk") is None


def test_scrub_contacts_tokenises_emails_and_drops_phones():
    from mielenosoitukset_fi.scripts.purge_personal_logs import scrub_contacts
    from mielenosoitukset_fi.utils import pseudonym

    snapshot = {
        "title": "Series",
        "organizers": [{"name": "Org", "email": "A@Example.test", "phone": "0400", "website": "https://x.test"}],
        "contact_email": "b@example.test",
    }
    out = scrub_contacts(snapshot)
    assert out["title"] == "Series"
    assert out["organizers"][0] == {
        "name": "Org", "website": "https://x.test", "email_token": pseudonym.token("email", "a@example.test"),
    }
    assert out["contact_email_token"] == pseudonym.token("email", "b@example.test") and "contact_email" not in out
    assert snapshot["organizers"][0]["email"] == "A@Example.test"  # input untouched


def test_deleted_series_snapshot_is_pseudonymised_after_a_year(db):
    from mielenosoitukset_fi.scripts import purge_personal_logs as purge

    docs = [
        {**MARK, "n": "old", "event": "delete_recu_demo", "timestamp": _days(366), "snapshot": {"organizers": [{"email": "a@example.test"}]}},
        {**MARK, "n": "fresh", "event": "delete_recu_demo", "timestamp": _days(100), "snapshot": {"organizers": [{"email": "a@example.test"}]}},
    ]
    db.admin_logs.delete_many(MARK)
    db.admin_logs.insert_many(docs)
    try:
        purge.purge(db, now=NOW)
        old = db.admin_logs.find_one({"n": "old", **MARK})
        assert "email" not in old["snapshot"]["organizers"][0] and old["snapshot"]["organizers"][0]["email_token"].startswith("ps1:")
        assert "anonymized_at" in old
        fresh = db.admin_logs.find_one({"n": "fresh", **MARK})
        assert fresh["snapshot"]["organizers"][0]["email"] == "a@example.test"
    finally:
        db.admin_logs.delete_many(MARK)
