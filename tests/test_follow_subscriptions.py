"""Follow subscriptions (tags and cities): confirmation mails, digests, caps, retention."""
import hashlib
import re
from datetime import datetime, timedelta, timezone

import pytest

from mielenosoitukset_fi.utils import follow_subscriptions as fs

ON = {fs.MAILS_FLAG: "true", fs.DIGEST_FLAG: "true"}
OFF = {fs.MAILS_FLAG: "0", fs.DIGEST_FLAG: "0"}
# Monday 30.11.2026 10:00 Helsinki.
MONDAY = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)
TAMPERE = {"kind": "city", "key": "tampere"}
ILMASTO = {"kind": "tag", "key": "ilmasto"}


@pytest.fixture(autouse=True)
def clean(db):
    for name in (fs.COLLECTION, "email_queue", "demonstrations"):
        db[name].delete_many({})
    yield
    for name in (fs.COLLECTION, "email_queue", "demonstrations"):
        db[name].delete_many({})


def row(db, email="a@example.test", **extra):
    doc = {"email": email, "status": "pending", "locale": "fi", "frequency": "weekly",
           "follows": [], "pending_follows": [TAMPERE, ILMASTO], "pending_frequency": "weekly",
           "consent_at": MONDAY, "consent_version": "2026-11-29", "created_at": MONDAY,
           "confirmation_requested_at": MONDAY, "confirmation_sent_at": None, "confirmation_count": 0, "events": []}
    doc.update(extra)
    return db[fs.COLLECTION].insert_one(doc).inserted_id


def confirmed(db, email="a@example.test", **extra):
    fields = {"status": "confirmed", "follows": [TAMPERE, ILMASTO], "pending_follows": [],
              "confirmed_at": MONDAY, "confirmation_requested_at": None}
    fields.update(extra)
    return row(db, email, **fields)


def demo(db, title, date, city="Tampere", tags=(), **extra):
    doc = {"title": title, "date": date, "start_time": "12:00", "city": city, "address": "Tori 1",
           "tags": list(tags), "approved": True, "hide": False, "rejected": False, "cancelled": False}
    doc.update(extra)
    return db.demonstrations.insert_one(doc).inserted_id


def test_nothing_is_queued_without_the_flags(db):
    row(db)
    confirmed(db, "b@example.test")
    demo(db, "A", "2026-12-05")
    assert fs.send_confirmations(db, now=MONDAY, environ=OFF) == {"enabled": False, "queued": 0}
    assert fs.send_digests(db, now=MONDAY, environ=OFF) == {"enabled": False, "queued": 0}
    assert db.email_queue.count_documents({}) == 0


def test_confirmation_is_queued_once_names_the_follows_and_stores_only_hashes(db):
    row_id = row(db)
    assert fs.send_confirmations(db, now=MONDAY, environ=ON) == {"enabled": True, "queued": 1}
    assert fs.send_confirmations(db, now=MONDAY, environ=ON)["queued"] == 0
    mail = db.email_queue.find_one({})
    assert mail["kind"] == fs.KIND and mail["recipients"] == ["a@example.test"]
    assert "Tampere, #ilmasto" in mail["body"]
    assert "List-Unsubscribe-Post" in mail["extra_headers"]
    token = re.search(r"seuranta=vahvista#t=([\w-]+)", mail["body"]).group(1)
    stored = db[fs.COLLECTION].find_one({"_id": row_id})
    assert stored["confirm_hash"] == hashlib.sha256(token.encode()).hexdigest() and token not in str(stored)
    assert "seuranta=peru#t=" in mail["body"]
    assert "/api/follow/unsubscribe?t=" in mail["extra_headers"]["List-Unsubscribe"]
    assert stored["events"][-1]["type"] == "confirmation_queued"


def test_a_confirmed_address_with_new_follows_gets_a_confirmation_for_exactly_those(db):
    row_id = confirmed(db, pending_follows=[{"kind": "city", "key": "oulu"}],
                       confirmation_requested_at=MONDAY, confirmation_sent_at=None)
    assert fs.send_confirmations(db, now=MONDAY, environ=ON)["queued"] == 1
    body = db.email_queue.find_one({})["body"]
    assert "Oulu" in body and "Tampere" not in body
    assert db[fs.COLLECTION].find_one({"_id": row_id})["follows"] == [TAMPERE, ILMASTO]


def test_weekly_digest_goes_out_monday_once_with_only_matching_public_demos(db):
    confirmed(db)
    keep = demo(db, "Ilmastomarssi", "2026-12-05", city="Oulu", tags=["Ilmasto"])
    city = demo(db, "Tampereen mielenosoitus", "2026-12-06")
    demo(db, "Muu", "2026-12-06", city="Oulu", tags=["muu"])
    demo(db, "Peruttu", "2026-12-06", cancelled=True)
    demo(db, "Hyväksymätön", "2026-12-06", approved=False)
    demo(db, "Piilotettu", "2026-12-06", hide=True)
    demo(db, "Liian kaukana", "2027-03-06")
    demo(db, "Mennyt", "2026-11-01")
    dry = fs.send_digests(db, now=MONDAY, environ=ON, dry_run=True)
    assert dry["weekly"] == 1 and db.email_queue.count_documents({}) == 0
    assert fs.send_digests(db, now=MONDAY, environ=ON)["queued"] == 1
    assert fs.send_digests(db, now=MONDAY + timedelta(minutes=30), environ=ON)["queued"] == 0
    mail = db.email_queue.find_one({})
    assert mail["subject"].startswith("Viikon mielenosoitukset")
    for shown in ("Ilmastomarssi", "Tampereen mielenosoitus"):
        assert shown in mail["body"]
    for hidden in ("Muu", "Peruttu", "Hyväksymätön", "Piilotettu", "Liian kaukana", "Mennyt"):
        assert hidden not in mail["body"]
    assert f"/demonstration/{keep}" in mail["body"] and f"/demonstration/{city}" in mail["body"]
    assert "seuranta=peru#t=" in mail["body"] and "List-Unsubscribe-Post" in mail["extra_headers"]


def test_weekly_digest_waits_for_monday_morning_and_claims_even_an_empty_week(db):
    confirmed(db)
    demo(db, "A", "2026-12-05")
    assert fs.send_digests(db, now=MONDAY - timedelta(days=1), environ=ON)["queued"] == 0  # Sunday
    assert fs.send_digests(db, now=MONDAY - timedelta(hours=2), environ=ON)["queued"] == 0  # before 09:00
    assert fs.send_digests(db, now=MONDAY, environ=ON)["queued"] == 1
    next_monday = MONDAY + timedelta(days=7)
    assert fs.send_digests(db, now=next_monday, environ=ON)["queued"] == 0  # nothing new
    demo(db, "B", "2026-12-20")
    assert fs.send_digests(db, now=next_monday + timedelta(minutes=30), environ=ON)["queued"] == 0  # week already claimed
    assert fs.send_digests(db, now=next_monday + timedelta(days=7), environ=ON)["queued"] == 1
    last = list(db.email_queue.find({}))[-1]["body"]
    assert "B" in last and "5.12.2026" not in last


def test_weekly_digest_includes_prior_previews_but_stops_at_sunday(db):
    # Helsinki Monday 09:00, in the ISO week spanning New Year.
    monday = datetime(2026, 12, 28, 7, tzinfo=timezone.utc)
    preview = demo(db, "Previously announced", "2026-12-28", tags=["ilmasto"])
    confirmed(db, notified=[str(preview)])
    demo(db, "Last Sunday", "2026-12-27")
    demo(db, "This Sunday", "2027-01-03", start_time="23:59")
    demo(db, "Next Monday", "2027-01-04", start_time="00:00")

    assert fs.send_digests(db, now=monday, environ=ON)["queued"] == 1
    body = db.email_queue.find_one({})["body"]
    assert body.count("Previously announced") == 1
    assert "This Sunday" in body
    assert "Last Sunday" not in body and "Next Monday" not in body
    assert fs.send_digests(db, now=monday + timedelta(hours=1), environ=ON)["queued"] == 0
    assert fs.send_digests(db, now=monday + timedelta(days=7), environ=ON)["queued"] == 1
    assert db.email_queue.count_documents({"body": {"$regex": "Next Monday"}}) == 1


def test_future_only_match_waits_for_its_week_across_summer_time_change(db):
    monday = datetime(2026, 3, 23, 7, tzinfo=timezone.utc)
    confirmed(db)
    demo(db, "Next week", "2026-03-30")
    assert fs.send_digests(db, now=monday, dry_run=True, environ=ON)["weekly"] == 0
    assert fs.send_digests(db, now=monday, environ=ON)["queued"] == 0
    next_run = datetime(2026, 3, 30, 6, tzinfo=timezone.utc)
    assert fs.send_digests(db, now=next_run, environ=ON)["queued"] == 1


def test_instant_digest_baselines_first_then_batches_and_respects_the_caps(db):
    confirmed(db, "i@example.test", frequency="instant", follows=[{"kind": "city", "key": "oulu"}])
    demo(db, "Vanha ilmoitus", "2026-12-05", city="Oulu")
    start = MONDAY + timedelta(days=1)
    assert fs.send_digests(db, now=start, environ=ON)["baselined"] == 1
    assert db.email_queue.count_documents({}) == 0
    demo(db, "Uusi 1", "2026-12-07", city="Oulu")
    assert fs.send_digests(db, now=start + timedelta(hours=1), environ=ON)["queued"] == 1
    demo(db, "Uusi 2", "2026-12-08", city="Oulu")
    assert fs.send_digests(db, now=start + timedelta(hours=2), environ=ON)["queued"] == 0  # gap
    assert fs.send_digests(db, now=start + timedelta(hours=8), environ=ON)["queued"] == 1
    mails = list(db.email_queue.find({}))
    assert len(mails) == 2 and "Vanha ilmoitus" not in mails[0]["body"] + mails[1]["body"]
    assert "Uusi 1" in mails[0]["body"] and "Uusi 2" in mails[1]["body"] and "Uusi 1" not in mails[1]["body"]
    for index in range(4):
        demo(db, f"Lisää {index}", "2026-12-09", city="Oulu")
        fs.send_digests(db, now=start + timedelta(hours=15 + index * 7), environ=ON)
    assert db.email_queue.count_documents({}) <= 2 + fs.INSTANT_DAILY_CAP


def test_a_long_digest_lists_at_most_fifteen_demos(db):
    confirmed(db)
    for index in range(20):
        demo(db, f"Tapahtuma {index}", "2026-12-05")
    fs.send_digests(db, now=MONDAY, environ=ON)
    body = db.email_queue.find_one({})["body"]
    assert body.count("/demonstration/") == fs.MAX_LISTED and "Lisäksi 5 muuta" in body


def test_pending_rows_get_no_digest(db):
    row(db)
    demo(db, "A", "2026-12-05")
    assert fs.send_digests(db, now=MONDAY, environ=ON)["queued"] == 0


def test_purge_removes_old_pending_rows_expired_waiting_follows_and_ended_subscriptions(db):
    row(db, "old@example.test", created_at=MONDAY - timedelta(days=15))
    row(db, "new@example.test")
    stale = confirmed(db, "stale@example.test", pending_follows=[ILMASTO],
                      confirm_expires_at=MONDAY - timedelta(days=8))
    confirmed(db, "ended@example.test", confirmed_at=MONDAY - timedelta(days=24 * 30 + 1))
    confirmed(db, "kept@example.test")
    assert fs.purge(db, now=MONDAY, dry_run=True) == {
        "dry_run": True, "pending_expired": 1, "waiting_follows_expired": 1, "subscriptions_ended": 1}
    assert fs.purge(db, now=MONDAY)["pending_expired"] == 1
    assert sorted(db[fs.COLLECTION].distinct("email")) == ["kept@example.test", "new@example.test", "stale@example.test"]
    assert db[fs.COLLECTION].find_one({"_id": stale})["pending_follows"] == []


def test_jobs_exist():
    from mielenosoitukset_fi.background_jobs.definitions import JOB_DEFINITION_MAP

    for key in ("deliver_follow_confirmations", "send_follow_digests", "purge_follow_subscriptions"):
        assert key in JOB_DEFINITION_MAP
