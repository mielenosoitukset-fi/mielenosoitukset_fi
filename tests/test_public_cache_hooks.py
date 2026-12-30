"""Edits and moderation drop the demonstration from the public caches at once.

Saves and decisions bump only ``last_modified``; the Go API's change watch reads
``updated_at``, so without these calls an edit or a take-down would stay in the
Go caches (and, with edge caching on, at the edge) until they expire.
"""
import pytest
from bson import ObjectId

from mielenosoitukset_fi.demonstrations import decisions
from mielenosoitukset_fi.utils import public_cache


class _Sender:
    def queue_email(self, *args, **kwargs):
        return True


class _Calls(list):
    seen: dict


@pytest.fixture
def invalidated(monkeypatch, db):
    calls = _Calls()
    seen = {}

    def record(demo_id, **kwargs):
        # What the Go API would reload at this moment: the write must be done.
        calls.append(str(demo_id))
        seen[str(demo_id)] = db.demonstrations.find_one({"_id": ObjectId(str(demo_id))})
        return True

    monkeypatch.setattr(public_cache, "invalidate_public_demo", record)
    calls.seen = seen
    return calls


def _actor():
    return {"user_id": str(ObjectId()), "username": "moderaattori"}


def _pending(db):
    return db.demonstrations.insert_one({
        "title": "Välimuistitesti", "date": "2030-01-01", "city": "Helsinki",
        "approved": False, "rejected": False,
    }).inserted_id


def test_save_invalidates_after_the_write(app, db, seeded_data, invalidated):
    from mielenosoitukset_fi.utils.classes.Demonstration import Demonstration

    demo_id = seeded_data["demo_id"]
    with app.app_context():
        demo = Demonstration.load_by_id(str(demo_id))
        invalidated.clear()
        demo.title = "Muokattu otsikko"
        demo.save()
    assert invalidated == [str(demo_id)]
    assert invalidated.seen[str(demo_id)]["title"] == "Muokattu otsikko"


def test_decisions_invalidate(app, db, invalidated):
    demo_id = _pending(db)
    with app.app_context():
        decisions.apply_demo_decision(db, demo_id, "approved", actor=_actor(), source="test",
                                      email_sender=_Sender(), notify_submitter=False)
        assert invalidated == [str(demo_id)]
        decisions.undo_demo_approval(db, demo_id, actor=_actor(), source="test")
        assert invalidated == [str(demo_id), str(demo_id)]
        decisions.apply_demo_decision(db, demo_id, "approved", actor=_actor(), source="test",
                                      email_sender=_Sender(), notify_submitter=False)
        decisions.apply_demo_decision(db, demo_id, "taken_down", actor=_actor(), source="test", reason="testi",
                                      email_sender=_Sender(), notify_submitter=False)
    assert invalidated == [str(demo_id)] * 4
    assert invalidated.seen[str(demo_id)]["taken_down"] is True


def test_failed_decisions_do_not_invalidate(app, db, invalidated):
    demo_id = _pending(db)
    with app.app_context():
        with pytest.raises(LookupError):
            decisions.apply_demo_decision(db, ObjectId(), "approved", actor=_actor(), source="test",
                                          email_sender=_Sender(), notify_submitter=False)
        with pytest.raises(decisions.UndoWindowClosed):
            decisions.undo_demo_approval(db, demo_id, actor=_actor(), source="test")
    assert invalidated == []


class _FailingFollowUp:
    """A database whose demonstrations collection fails every update_one.

    The decision's own conditional write (find_one_and_update) still goes
    through, so this is a database error after the decision is committed.
    """

    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        if name == "demonstrations":
            return _FailingCollection(self._db.demonstrations)
        return getattr(self._db, name)

    def __getitem__(self, name):
        return self.demonstrations if name == "demonstrations" else self._db[name]


class _FailingCollection:
    def __init__(self, collection):
        self._collection = collection

    def update_one(self, *args, **kwargs):
        raise RuntimeError("database error after the decision")

    def __getattr__(self, name):
        return getattr(self._collection, name)


def test_committed_decisions_invalidate_even_if_a_later_write_fails(app, db, invalidated):
    demo_id = _pending(db)
    with app.app_context():
        with pytest.raises(RuntimeError):
            decisions.apply_demo_decision(_FailingFollowUp(db), demo_id, "approved", actor=_actor(), source="test",
                                          email_sender=_Sender(), notify_submitter=False)
        assert invalidated == [str(demo_id)]
        assert invalidated.seen[str(demo_id)]["approved"] is True
        with pytest.raises(RuntimeError):
            decisions.undo_demo_approval(_FailingFollowUp(db), demo_id, actor=_actor(), source="test")
    assert invalidated == [str(demo_id)] * 2
    assert invalidated.seen[str(demo_id)]["approved"] is False


def test_merge_invalidates_the_hidden_duplicate_too(app, db, seeded_data, invalidated):
    from mielenosoitukset_fi.utils.classes.Demonstration import Demonstration

    primary_doc = db.demonstrations.find_one({"_id": seeded_data["demo_id"]})
    duplicate_doc = {key: value for key, value in primary_doc.items() if key not in ("_id", "moderation_decision", "slug")}
    duplicate_doc.update({"_id": ObjectId(), "aliases": []})
    db.demonstrations.insert_one(duplicate_doc)
    with app.app_context():
        Demonstration.from_dict(primary_doc).merge(str(duplicate_doc["_id"]))
    assert str(duplicate_doc["_id"]) in invalidated
    assert invalidated.seen[str(duplicate_doc["_id"])]["hide"] is True
    assert str(primary_doc["_id"]) in invalidated


def test_series_break_cancel_bumps_the_public_version(db, monkeypatch, invalidated):
    from mielenosoitukset_fi.scripts import repeat_v2

    monkeypatch.setattr(repeat_v2, "demonstrations_collection", db.demonstrations)
    monkeypatch.setattr(repeat_v2, "DRY_RUN", False, raising=False)
    parent = {"_id": ObjectId(), "break_dates": ["2030-02-01"]}
    child_id = db.demonstrations.insert_one({"parent": parent["_id"], "date": "2030-02-01", "title": "Tauko"}).inserted_id
    assert repeat_v2.mark_break_children_cancelled(parent) == 1
    child = db.demonstrations.find_one({"_id": child_id})
    assert child["cancelled"] is True
    assert child["updated_at"] == child["cancelled_at"]
    # The cached page is dropped after the write, not only left to the change watch.
    assert invalidated == [str(child_id)]
    assert invalidated.seen[str(child_id)]["cancelled"] is True


def test_a_decision_whose_precondition_fails_does_not_invalidate(app, db, invalidated):
    """only_if is checked in the same transition; when it fails nothing is decided."""
    demo_id = _pending(db)
    with app.app_context():
        result = decisions.apply_demo_decision(db, demo_id, "approved", actor=_actor(), source="test",
                                               email_sender=_Sender(), notify_submitter=False,
                                               only_if={"moderation_decision": {"$exists": False},
                                                        "title": "not this title"})
    assert result.changed is False and result.decision_id == ""
    assert invalidated == []
    assert db.demonstrations.find_one({"_id": demo_id}).get("approved") is not True


def test_a_reconciled_decision_still_invalidates(app, db, invalidated):
    """A repeated decision finds the state already set and reconciles it."""
    demo_id = _pending(db)
    with app.app_context():
        for _ in range(2):
            decisions.apply_demo_decision(db, demo_id, "approved", actor=_actor(), source="test",
                                          email_sender=_Sender(), notify_submitter=False)
    assert invalidated == [str(demo_id)] * 2
