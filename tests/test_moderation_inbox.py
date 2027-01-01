"""Homepage queues use case permissions, activity and assignment deadlines."""

from datetime import timedelta

from bson import ObjectId
from pymongo.errors import ExecutionTimeout

from mielenosoitukset_fi.utils.time_utils import utcnow
from tests.conftest import _client_for_user
from tests.test_city_scoped_admin import _create_scoped_admin


def _inbox(client, query=""):
    response = client.get("/admin/dashboard" + query)
    assert response.status_code == 200
    return response.get_data(as_text=True).split('id="moderation"', 1)[1].split("</section>", 1)[0]


def _case(db, number, meta, **extra):
    now = utcnow()
    return db.cases.insert_one({
        "type": "new_demo", "running_num": number, "created_at": now, "updated_at": now,
        "meta": meta, **extra,
    }).inserted_id


def test_inbox_activity_and_closed_precedence(admin_client, db, seeded_data):
    now = utcnow()
    old = now - timedelta(days=30)
    _case(db, 701, {"info_state": "answered", "info_answered_at": now}, created_at=old)
    _case(db, 702, {"info_state": "awaiting"})
    _case(db, 703, {"superior_needed": True, "escalation_level": 3})
    _case(db, 704, {"closed": True, "closed_at": now, "info_state": "answered", "superior_needed": True})
    _case(db, 705, {"closed": True, "closed_at": old})
    work = _inbox(admin_client, "?inbox=bad&inbox_page=bad")
    assert work.index("#701") < work.index("#703")
    assert "#702" not in work and "#704" not in work
    assert "#702" in _inbox(admin_client, "?inbox=awaiting")
    escalated = _inbox(admin_client, "?inbox=escalated")
    assert "#703" in escalated and "· OT" in escalated and "#704" not in escalated
    recent = _inbox(admin_client, "?inbox=closed")
    assert "#704" in recent and "#705" not in recent and "Lue vastaus" not in recent
    replies = _inbox(admin_client, "?inbox=answered")
    assert "#701" in replies and "#704" not in replies


def test_support_followups_and_paging(admin_client, db, seeded_data):
    mail = {"timestamp": utcnow(), "message": "PRIVATE BODY"}
    for i in range(11):
        _case(db, 800+i, {}, type="support_ticket", suggestion={"messages": [mail], "subject": "Help"})
    _case(db, 811, {}, type="support_ticket", suggestion={"messages": [mail, {**mail, "direction": "out"}]})
    first = _inbox(admin_client, "?inbox=answered")
    second = _inbox(admin_client, "?inbox=answered&inbox_page=2")
    assert first.count('class="case-card"') == 10 and 'inbox_page=2' in first
    assert second.count('class="case-card"') == 1
    assert "#811" not in first + second and "PRIVATE BODY" not in first + second


def test_scoped_counts_deadlines_and_links(app, db, seeded_data):
    now = utcnow()
    permissions = ["LIST_CASES", "VIEW_CASE", "EDIT_CASE", "ACCEPT_DEMO"]
    client = _client_for_user(app, _create_scoped_admin(db, ["turku"], permissions))
    for number, city in [(901, "turku"), (902, "tampere"), (903, "turku"), (904, "turku")]:
        assignment = {"review_deadline_at": now - timedelta(hours=2), "escalated": number == 903}
        if number == 904:
            assignment = {"assigned_at": now - timedelta(days=20), "review_deadline_at": None}
        demo = db.demonstrations.insert_one({
            "city": city.title(), "city_key": city, "title": city, "city_assignment": assignment,
        }).inserted_id
        _case(db, number, {}, demo_id=str(demo))
    before = list(db.cases.find())
    overdue = _inbox(client, "?inbox=overdue")
    assert "#901" in overdue and "Myöhässä <strong class=\"ms-1\">1" in overdue
    assert all(f"#{n}" not in overdue for n in (902, 903, 904))
    assert list(db.cases.find()) == before
    assert "#902" not in _inbox(client)


def test_no_moderation_scope_no_inbox(user_client):
    assert 'id="moderation"' not in user_client.get("/admin/dashboard").get_data(as_text=True)


def test_timeout_leaves_existing_dashboard_available(admin_client, db, monkeypatch):
    original = type(db.cases).aggregate

    def timeout(collection, pipeline, **kwargs):
        if collection.name == "cases" and "$facet" in pipeline[-1]:
            raise ExecutionTimeout("timeout")
        return original(collection, pipeline, **kwargs)

    monkeypatch.setattr(type(db.cases), "aggregate", timeout)
    body = admin_client.get("/admin/dashboard").get_data(as_text=True)
    assert "Käsittelyjonoa ei voitu ladata." in body and 'id="stat-users-total"' in body
