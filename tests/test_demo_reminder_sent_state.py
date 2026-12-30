"""Reminders are queued one by one and marked after queueing. All reminders here
are made up."""
import sched
import sys
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from bson import ObjectId

from config import Config
from mielenosoitukset_fi.emailer.EmailSender import EmailSender
from mielenosoitukset_fi.scripts import send_demo_reminders


class _Queue:
    """The email queue collection, with chosen errors for chosen addresses."""

    def __init__(self, collection):
        self.collection = collection
        self.errors = {}

    def insert_one(self, job):
        [address] = job["recipients"]
        if address in self.errors:
            raise self.errors.pop(address)
        return self.collection.insert_one(job)

    def count_documents(self, query):
        return self.collection.count_documents(query)


@pytest.fixture
def queue(db, monkeypatch):
    """The queue of a real sender without a worker, so queued rows stay in it."""
    config = Config()
    config.ENABLE_EMAIL_WORKER = False
    sender = EmailSender(config)
    sender._db = db
    queue = sender._queue_collection = _Queue(db.email_queue)
    queue.addresses = lambda: [
        job["recipients"][0] for job in db.email_queue.find({"instance_id": sender._instance_id}).sort("_id", 1)]
    monkeypatch.setattr(sys.modules[EmailSender.__module__], "time", SimpleNamespace(
        sleep=lambda seconds: pytest.fail("the sender waited for the queue")))
    monkeypatch.setattr(send_demo_reminders, "email_sender", sender)
    monkeypatch.setattr(send_demo_reminders, "scheduler", sched.scheduler(time.time, time.sleep))
    monkeypatch.setattr(send_demo_reminders, "public_demo_path", lambda doc, database: "/demonstration/esimerkki")
    monkeypatch.setattr(send_demo_reminders, "should_send_reminder", lambda day, start, now, stage: stage == "day_of")
    yield queue
    db.email_queue.delete_many({"instance_id": sender._instance_id})


@pytest.fixture
def reminders(db, monkeypatch):
    """Three reminders, each of its own demonstration that starts in half an hour."""
    # Less than two hours before the start the send time is now, so nothing waits.
    start = datetime.now() + timedelta(minutes=30)
    demos, rows = {}, []
    for address in ("yksi@example.test", "kaksi@example.test", "kolme@example.test"):
        demo = SimpleNamespace(_id=ObjectId(), parent=None, slug=None, title="Esimerkki",
                               date=start.strftime("%Y-%m-%d"), start_time=start.strftime("%H:%M"),
                               city="Helsinki", address="Senaatintori", description="")
        demos[demo._id] = demo
        rows.append({"_id": ObjectId(), "demonstration_id": demo._id, "user_email": address})
    monkeypatch.setattr(send_demo_reminders.Demonstration, "from_dict", lambda data: demos[data["_id"]])
    db.demonstrations.insert_many([{"_id": demo_id} for demo_id in demos])
    db.demo_reminders.insert_many(rows)
    yield rows
    db.demonstrations.delete_many({"_id": {"$in": list(demos)}})
    db.demo_reminders.delete_many({"_id": {"$in": [row["_id"] for row in rows]}})


def _stages(db, reminders):
    return [db.demo_reminders.find_one({"_id": row["_id"]}).get("sent_stages", []) for row in reminders]


def test_each_reminder_is_queued_and_marked_once(db, queue, reminders):
    # No worker runs, so every queued row stays in the queue during both runs.
    for _ in range(2):
        send_demo_reminders.send_reminders_scheduled()
        assert queue.addresses() == ["yksi@example.test", "kaksi@example.test", "kolme@example.test"]
        assert _stages(db, reminders) == [["day_of"]] * 3


def test_second_run_queues_the_remaining_reminders(db, queue, reminders):
    queue.errors["kaksi@example.test"] = SystemExit()
    with pytest.raises(SystemExit):
        send_demo_reminders.send_reminders_scheduled()
    assert queue.addresses() == ["yksi@example.test"]
    assert _stages(db, reminders) == [["day_of"], [], []]

    send_demo_reminders.send_reminders_scheduled()
    assert sorted(queue.addresses()) == ["kaksi@example.test", "kolme@example.test", "yksi@example.test"]
    assert _stages(db, reminders) == [["day_of"]] * 3


def test_only_queued_reminders_are_marked(db, queue, reminders, monkeypatch):
    messages = []
    monkeypatch.setattr(send_demo_reminders.logger, "error", lambda message, *args: messages.append(message % args))
    queue.errors["kaksi@example.test"] = RuntimeError("kaksi@example.test")
    send_demo_reminders.send_reminders_scheduled()
    assert queue.addresses() == ["yksi@example.test", "kolme@example.test"]
    assert _stages(db, reminders) == [["day_of"], [], ["day_of"]]
    assert [message for message in messages if message.startswith("Sending")] == [
        f"Sending a reminder of demonstration {reminders[1]['demonstration_id']} failed: RuntimeError"]


def test_stage_marked_by_another_run_is_not_queued_again(db, queue, reminders, monkeypatch):
    run = send_demo_reminders.scheduler.run

    def marked_before_queueing():
        db.demo_reminders.update_one({"_id": reminders[0]["_id"]}, {"$push": {"sent_stages": "day_of"}})
        run()

    monkeypatch.setattr(send_demo_reminders.scheduler, "run", marked_before_queueing)
    send_demo_reminders.send_reminders_scheduled()
    assert queue.addresses() == ["kaksi@example.test", "kolme@example.test"]
    assert _stages(db, reminders) == [["day_of"]] * 3
