"""Reminder emails link a series occurrence to its series page, and a failed
lookup never stops the reminder."""
import inspect
import io
from datetime import date, time
from types import SimpleNamespace

from bson import ObjectId

from mielenosoitukset_fi.scripts import send_demo_reminders


class _Scheduler:
    def __init__(self):
        self.calls = []

    def enterabs(self, when, priority, action, argument=()):
        self.calls.append(argument)


def _schedule(db, monkeypatch, lookup):
    scheduler = _Scheduler()
    monkeypatch.setattr(send_demo_reminders, "scheduler", scheduler)
    monkeypatch.setattr(send_demo_reminders, "open", lambda *a, **k: io.StringIO(), raising=False)
    monkeypatch.setattr(send_demo_reminders, "public_demo_path", lookup)
    demo = SimpleNamespace(_id=ObjectId(), parent=ObjectId(), slug="viikko-5", title="Viikko", date="2030-01-01",
                           start_time="12:00", city="Helsinki", address="Senaatintori", description="")
    reminder_id = db.demo_reminders.insert_one({"user_email": "muistutus@example.test", "sent_stages": []}).inserted_id
    reminder = {"_id": reminder_id, "user_email": "muistutus@example.test"}
    send_demo_reminders.schedule_reminder(reminder, demo, date(2030, 1, 1), time(12, 0), "day_of", db)
    return demo, scheduler, db.demo_reminders.find_one({"_id": reminder_id})


def test_reminder_uses_the_series_page(db, monkeypatch):
    demo, scheduler, stored = _schedule(db, monkeypatch, lambda doc, database: f"/demonstration/{doc['parent']}/children?occurrence={doc['slug']}")
    assert scheduler.calls[0][4]["demo_path"] == f"/demonstration/{demo.parent}/children?occurrence=viikko-5"
    assert stored["sent_stages"] == ["day_of"]


def test_failed_lookup_still_schedules_the_reminder(db, monkeypatch):
    def broken(doc, database):
        raise RuntimeError("database unavailable")

    demo, scheduler, stored = _schedule(db, monkeypatch, broken)
    assert len(scheduler.calls) == 1
    context = scheduler.calls[0][4]
    assert context["demo_path"] is None and context["demo_id"] == str(demo._id)
    assert stored["sent_stages"] == ["day_of"]


def test_invite_survives_a_failed_series_lookup(app, db, user_client, seeded_data, monkeypatch):
    def broken(doc, database):
        raise RuntimeError("database unavailable")

    links = []
    view = inspect.unwrap(app.view_functions["api.invite_friends"])
    monkeypatch.setitem(view.__globals__, "public_demo_path", broken)
    monkeypatch.setitem(view.__globals__, "create_notification", lambda **kwargs: links.append(kwargs["link"]))
    monkeypatch.setitem(app.extensions, "socketio", SimpleNamespace(emit=lambda *args, **kwargs: None))
    demo_id = seeded_data["demo_id"]
    friend_id = ObjectId()
    response = user_client.post(f"/api/demonstrations/{demo_id}/invite", json={"friend_ids": [str(friend_id)]})
    assert response.status_code == 200, response.get_data(as_text=True)[:300]
    assert links == [f"/demonstration/{demo_id}"]
