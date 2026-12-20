"""Each write path that can change a public demonstration page purges it afterwards.

The static guard (test_demo_write_purge_coverage.py) proves every writing file has a
purge call; these tests prove the calls fire with the right id after the write.
"""
from datetime import datetime

import pytest
from bson import ObjectId

from mielenosoitukset_fi.utils import public_cache


@pytest.fixture
def purged(monkeypatch, db):
    calls = []
    seen = {}

    def record(demo_id, **kwargs):
        calls.append(str(demo_id))
        # What the Go API would reload at this moment: the write must be done.
        seen[str(demo_id)] = db.demonstrations.find_one({"_id": ObjectId(str(demo_id))})
        return True

    monkeypatch.setattr(public_cache, "invalidate_public_demo", record)
    record.calls, record.seen = calls, seen
    return record


def _approved(db, **extra):
    doc = {"title": "Puhdistustesti", "date": "2030-01-01", "city": "Helsinki",
           "approved": True, "rejected": False, **extra}
    return db.demonstrations.insert_one(doc).inserted_id


class _User:
    def __init__(self, name):
        self.id = str(ObjectId())
        self._id = self.id
        self.username = name


ACTOR = {"user_id": "u1", "username": "moderaattori"}


def test_urgent_takedown_request_purges_and_applies(app, db, purged):
    from mielenosoitukset_fi.utils import demo_takedown

    demo_id = _approved(db)
    applied = []
    with app.app_context():
        result = demo_takedown.request_take_down(
            db, demo_id, _User("a"), "syy", urgent=True,
            apply=lambda reason: applied.append(reason), actor=ACTOR)
    assert result == "taken_down" and applied == ["syy"]
    assert purged.calls and set(purged.calls) == {str(demo_id)}
    assert demo_takedown.REVIEW_FIELD in purged.seen[str(demo_id)]


def test_second_admin_confirmation_purges(app, db, purged):
    from mielenosoitukset_fi.utils import demo_takedown

    demo_id = _approved(db)
    applied = []
    with app.app_context():
        demo_takedown.request_take_down(db, demo_id, _User("a"), "syy", urgent=False,
                                        apply=applied.append, actor=ACTOR)
        purged.calls.clear()
        assert demo_takedown.confirm_take_down(db, demo_id, _User("b"), apply=applied.append,
                                               actor=ACTOR) == "taken_down"
    assert applied == ["syy"]
    assert purged.calls and set(purged.calls) == {str(demo_id)}


def test_withdrawn_takedown_request_purges(app, db, purged):
    from mielenosoitukset_fi.utils import demo_takedown

    demo_id = _approved(db)
    user = _User("a")
    with app.app_context():
        demo_takedown.request_take_down(db, demo_id, user, "syy", urgent=False,
                                        apply=lambda reason: None, actor=ACTOR)
        purged.calls.clear()
        demo_takedown.cancel_take_down_request(db, demo_id, user, actor=ACTOR)
    assert purged.calls == [str(demo_id)]
    assert demo_takedown.REVIEW_FIELD not in purged.seen[str(demo_id)]


def test_city_assignment_writes_purge(app, db, purged):
    from mielenosoitukset_fi.utils import city_assignment

    demo_id = _approved(db, approved=False)
    admins = [{"user_id": ObjectId(), "email": "a@example.test"}]
    with app.app_context():
        city_assignment.assign_demo_to_city(
            db, demo_id, "helsinki", admins, template_name="t.html", subject="s", context={})
        assert purged.calls == [str(demo_id)]
        assert "city_assignment" in purged.seen[str(demo_id)]
        # Move the deadline back so the touch really changes it (the assign and the
        # touch can otherwise land on the same stored millisecond).
        db.demonstrations.update_one(
            {"_id": demo_id}, {"$set": {"city_assignment.assigned_at": datetime(2020, 1, 1),
                                        "city_assignment.review_deadline_at": datetime(2020, 1, 2)}})
        assert city_assignment.touch_city_assignment(db, demo_id) is True
        assert city_assignment.mark_escalated(db, demo_id) is True
        assert city_assignment.clear_city_assignment(db, demo_id) is True
    assert purged.calls == [str(demo_id)] * 4
    assert "city_assignment" not in purged.seen[str(demo_id)]


def test_city_assignment_that_changes_nothing_does_not_purge(app, db, purged):
    from mielenosoitukset_fi.utils import city_assignment

    demo_id = _approved(db)
    with app.app_context():
        assert city_assignment.clear_city_assignment(db, demo_id) is False
        assert city_assignment.mark_escalated(db, demo_id) is False
    assert purged.calls == []


def test_rollback_commit_purges_after_the_write(app, db, purged):
    from mielenosoitukset_fi.demonstrations.rollback import commit_rollback

    demo_id = _approved(db, title="Vanha")
    metadata = {"demo_id": str(demo_id), "edited_by": "u1"}
    with app.app_context():
        previous = commit_rollback(db, {"_id": demo_id}, {"title": "Palautettu"}, metadata)
        assert previous["title"] == "Vanha"
        assert commit_rollback(db, {"_id": ObjectId()}, {"title": "x"}, metadata) is None
    assert purged.calls == [str(demo_id)]
    assert purged.seen[str(demo_id)]["title"] == "Palautettu"


def test_related_demo_links_purge_both_pages(app, db, purged):
    from mielenosoitukset_fi.utils import related_demos

    first, second = _approved(db), _approved(db)
    with app.app_context():
        assert related_demos.link(db, first, second) is True
        assert set(purged.calls) == {str(first), str(second)}
        purged.calls.clear()
        assert related_demos.unlink(db, first, second) is True
    assert set(purged.calls) == {str(first), str(second)}


def test_suggestion_apply_purges_the_edited_demo(admin_client, db, seeded_data, purged):
    demo_id = seeded_data["demo_id"]
    response = admin_client.post(
        f"/admin/demo/suggestions/{seeded_data['suggestion_id']}/apply",
        data={"apply_field": "title"}, follow_redirects=False)
    assert response.status_code == 302
    assert purged.calls == [str(demo_id)]
    after = purged.seen[str(demo_id)]
    assert after["title"] == "Updated Climate March"
    assert after["updated_at"] is not None


def test_admin_approval_route_purges(admin_client, db, seeded_data, purged):
    demo_id = seeded_data["pending_demo_id"]
    assert admin_client.post(f"/api/admin/demo/{demo_id}/approve").status_code == 200
    assert str(demo_id) in purged.calls
    assert purged.seen[str(demo_id)]["approved"] is True


def test_admin_edit_route_purges(admin_client, db, seeded_data, purged):
    demo_id = seeded_data["demo_id"]
    current = db.demonstrations.find_one({"_id": demo_id})
    response = admin_client.post(
        f"/admin/demo/edit_demo/{demo_id}",
        data={"title": "Siirretty otsikko", "date": current["date"], "city": "Tampere"},
        follow_redirects=False)
    assert response.status_code == 302
    assert str(demo_id) in purged.calls
    assert purged.seen[str(demo_id)]["title"] == "Siirretty otsikko"
    assert purged.seen[str(demo_id)]["city"] == "Tampere"


def test_admin_delete_purges(admin_client, db, seeded_data, purged):
    demo_id = seeded_data["pending_demo_id"]
    response = admin_client.post(
        "/admin/demo/delete_demo", json={"demo_id": str(demo_id)}, follow_redirects=False)
    assert db.demonstrations.find_one({"_id": demo_id}) is None, response.status_code
    assert str(demo_id) in purged.calls
    assert purged.seen[str(demo_id)] is None
