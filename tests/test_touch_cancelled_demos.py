from datetime import datetime, timedelta

from bson import ObjectId

from mielenosoitukset_fi.scripts import touch_cancelled_demos as job


def _demo(db, **fields):
    demo_id = ObjectId()
    db.demonstrations.insert_one({"_id": demo_id, "title": "x", **fields})
    return demo_id


def test_touches_only_demos_whose_cancellation_is_newer_than_updated_at(db):
    base = datetime(2026, 11, 1, 12, 0, 0)
    stale = _demo(db, cancelled=True, cancelled_at=base + timedelta(days=1), updated_at=base)
    missing = _demo(db, cancelled=True, cancelled_at=base)
    restored = _demo(db, cancelled=False, restored_at=base + timedelta(days=2), updated_at=base)
    fresh = _demo(db, cancelled=True, cancelled_at=base, updated_at=base + timedelta(days=3))
    plain = _demo(db, updated_at=base)

    assert job.main(db, dry_run=True) == {"dry_run": True, "stale": 3}
    assert db.demonstrations.find_one({"_id": stale})["updated_at"] == base

    result = job.main(db)
    assert result["touched"] == 3
    assert set(result["ids"]) == {str(stale), str(missing), str(restored)}
    for demo_id in (stale, missing, restored):
        assert db.demonstrations.find_one({"_id": demo_id})["updated_at"] > base + timedelta(days=3)
    assert db.demonstrations.find_one({"_id": fresh})["updated_at"] == base + timedelta(days=3)
    assert db.demonstrations.find_one({"_id": plain})["updated_at"] == base
    assert db.admin_logs.find_one({"event": "touch_cancelled_demos"})["details"]["touched"] == 3

    assert job.main(db) == {"already_done": True}


def test_can_be_disabled(db, monkeypatch):
    monkeypatch.setenv("TOUCH_CANCELLED_DEMOS_DISABLED", "1")
    assert job.main(db) == {"disabled": True}
