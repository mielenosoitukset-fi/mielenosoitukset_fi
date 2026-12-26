"""Reminder emails attach the calendar event under a readable file name, and
reminder errors are logged briefly."""
from datetime import date, datetime, time
from pathlib import Path
from types import SimpleNamespace

import pytest
from bson import ObjectId

from mielenosoitukset_fi.scripts import send_demo_reminders


class _Scheduler:
    def __init__(self):
        self.calls = []
        self.runs = 0

    def enterabs(self, when, priority, action, argument=()):
        self.calls.append((action, argument))

    def run(self):
        self.runs += 1


@pytest.fixture
def scheduler(monkeypatch):
    scheduler = _Scheduler()
    monkeypatch.setattr(send_demo_reminders, "scheduler", scheduler)
    monkeypatch.setattr(send_demo_reminders, "public_demo_path", lambda doc, database: "/demonstration/esimerkki")
    return scheduler


def _demo(title, start_time="12:00"):
    return SimpleNamespace(_id=ObjectId(), parent=None, slug=None, title=title, date="2030-01-01",
                           start_time=start_time, city="Helsinki", address="Senaatintori", description="")


def _reminder(db, demo, **fields):
    reminder = {"demonstration_id": demo._id, "sent_stages": [], **fields}
    reminder["_id"] = db.demo_reminders.insert_one(dict(reminder)).inserted_id
    return reminder


def _stages(db, reminder):
    return db.demo_reminders.find_one({"_id": reminder["_id"]})["sent_stages"]


@pytest.mark.parametrize("title, expected", [
    ('Ääni kaikille: "Ilmasto", nyt!', "Ääni_kaikille_Ilmasto_nyt_2030-01-01_day_of.ics"),
    ("Yksi\r\nkaksi\tkolme", "Yksi_kaksi_kolme_2030-01-01_day_of.ics"),
    ("...", "mielenosoitus_2030-01-01_day_of.ics"),
    ("a" * 300, "a" * 80 + "_2030-01-01_day_of.ics"),
])
def test_attachment_name_is_readable(title, expected):
    assert send_demo_reminders.calendar_attachment_name(title, "2030-01-01", "day_of") == expected


def test_calendar_file_is_read_and_removed(db, scheduler, monkeypatch):
    queued = []
    monkeypatch.setattr(send_demo_reminders, "email_sender", SimpleNamespace(
        queue_email=lambda **kwargs: queued.append(kwargs), _die_when_no_jobs=lambda: True))
    demo = _demo("Ääni kaikille")
    reminder = _reminder(db, demo, user_email="muistutus@example.test")
    send_demo_reminders.schedule_reminder(reminder, demo, date(2030, 1, 1), time(12, 0), "day_of", db)
    argument = scheduler.calls[0][1]
    [attachment] = argument[5]
    path = Path(attachment["path"])
    assert path.name.startswith("reminder-") and path.suffix == ".ics"
    assert attachment["filename"] == "Ääni_kaikille_2030-01-01_day_of.ics"
    assert _stages(db, reminder) == ["day_of"]

    send_demo_reminders.send_email_later(datetime(2000, 1, 1), *argument[1:])

    [sent] = queued[0]["attachments"]
    assert sent["content"].startswith(b"BEGIN:VCALENDAR")
    assert "SUMMARY:Ääni kaikille".encode("utf-8") in sent["content"]
    assert not path.exists()


def test_reminders_are_prepared_one_by_one(db, scheduler, monkeypatch):
    broken_time, no_address, fine = _demo("Aika", start_time="kohta"), _demo("Osoite"), _demo("Kunnossa")
    demos = {demo._id: demo for demo in (broken_time, no_address, fine)}
    reminders = [
        _reminder(db, broken_time, user_email="yksi@example.test"),
        _reminder(db, no_address),
        _reminder(db, fine, user_email="kaksi@example.test"),
    ]
    monkeypatch.setattr(send_demo_reminders.Demonstration, "from_dict", lambda data: demos[data["_id"]])
    db.demonstrations.insert_many([{"_id": demo_id} for demo_id in demos])
    try:
        send_demo_reminders.send_reminders_scheduled(force_all=True)
    finally:
        db.demonstrations.delete_many({"_id": {"$in": list(demos)}})

    every_stage = [stage for stage, _ in send_demo_reminders.REMINDER_STAGES]
    assert [_stages(db, reminder) for reminder in reminders] == [[], [], every_stage]
    assert [argument[3] for _, argument in scheduler.calls] == [["kaksi@example.test"]] * len(every_stage)
    assert scheduler.runs == 1


def test_send_error_log_names_the_error_type(monkeypatch):
    messages = []

    def broken(*args):
        raise RuntimeError("vastaanottaja@example.test")

    monkeypatch.setattr(send_demo_reminders, "send_email_later", broken)
    monkeypatch.setattr(send_demo_reminders.logger, "error", lambda message, *args: messages.append(message % args))
    send_demo_reminders._send_scheduled_reminder(None, "", "", [], {"demo_id": "esimerkki"}, [])
    assert messages == ["Sending a reminder of demonstration esimerkki failed: RuntimeError"]
