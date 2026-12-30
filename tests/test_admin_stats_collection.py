from datetime import datetime, timedelta

from bson import ObjectId

from mielenosoitukset_fi.utils.time_utils import utcnow
from tests.conftest import _client_for_user


def test_overall_24h_initial_render_matches_helsinki_api(admin_client, db):
    from mielenosoitukset_fi.admin.admin_bp import HELSINKI_TZ

    now = datetime.now(HELSINKI_TZ).replace(second=0, microsecond=0)
    label = now.strftime("%H:%M")
    db.d_analytics.delete_many({})
    db.d_analytics.insert_one(
        {
            "_id": ObjectId(),
            "analytics": {
                now.strftime("%Y-%m-%d"): {
                    str(now.hour): {str(now.minute): 7}
                }
            },
        }
    )

    page = admin_client.get("/admin/analytics/overall_24h?interval=1")
    payload = admin_client.get(
        "/admin/api/analytics/overall_24h?interval=1"
    ).get_json()

    assert page.status_code == 200
    assert f"<td>{label}</td><td>7</td>" in page.get_data(as_text=True)
    assert payload["data"][payload["labels"].index(label)] == 7


def _analytics_demo(index, *, editor_id=None):
    demo_id = ObjectId()
    demo = {
        "_id": demo_id,
        "title": f"Analytics demo {index:02d}",
        "date": (utcnow().date() + timedelta(days=30)).isoformat(),
        "approved": True,
        "editors": [editor_id] if editor_id else [],
        "organizers": [],
    }
    return demo_id, demo


def _pageview(demo_id, count=1, resource_id=None):
    """One server-side page view counter row, as record_site_analytics writes."""
    return {
        "_id": ObjectId(),
        "date": utcnow().date().isoformat(),
        "hour": 12,
        "page_type": "demonstration",
        "resource_id": resource_id or str(demo_id),
        "count": count,
    }


def test_list_and_demo_page_count_views_the_same_way(admin_client, db):
    db.site_analytics.delete_many({})
    demo_id, demo = _analytics_demo(70)
    demo.update(slug="sama-luku", start_time="12:00", city="Helsinki", address="Kauppatori")
    db.demonstrations.insert_one(demo)
    # Views under the id and under the slug both belong to the demo.
    db.site_analytics.insert_many(
        [_pageview(demo_id, 2), _pageview(demo_id, 3, resource_id="sama-luku")]
    )
    db.analytics.insert_one({"_id": ObjectId(), "demo_id": demo_id, "timestamp": utcnow()})

    payload = admin_client.get("/admin/api/stats/summary?include_past=1").get_json()
    row = next(row for row in payload["analytics"]["rows"] if row["id"] == str(demo_id))
    assert row["views"] == 5
    page = admin_client.get(f"/admin/analytics/demonstration/{demo_id}").get_data(as_text=True)
    assert ">5<" in page.replace(" ", "")


def test_stats_collection_uses_deterministic_server_pagination(
    admin_client, db
):
    db.site_analytics.delete_many({})
    demos = [_analytics_demo(index) for index in range(45)]
    db.demonstrations.insert_many([demo for _, demo in demos])
    db.site_analytics.insert_many([_pageview(demo_id) for demo_id, _ in demos])

    first = admin_client.get("/admin/stats?include_past=1&page=1&per_page=20")
    second = admin_client.get("/admin/stats?include_past=1&page=2&per_page=20")

    assert first.status_code == 200
    assert second.status_code == 200
    first_page = first.get_data(as_text=True)
    second_page = second.get_data(as_text=True)
    assert "Analytics demo 00" in first_page
    assert "Analytics demo 19" in first_page
    assert "Analytics demo 20" not in first_page
    assert "Analytics demo 19" not in second_page
    assert "Analytics demo 20" in second_page
    assert "Analytics demo 39" in second_page
    assert "Näytetään 21–40 / 45 mielenosoituksesta" in second_page
    assert "include_past=1" in second_page
    assert "per_page=20" in second_page


def test_scoped_analytics_viewer_only_sees_allowed_demo_counts(
    app, db, seeded_data
):
    db.users.update_one(
        {"_id": seeded_data["user_id"]},
        {"$set": {"role": "admin", "global_admin": False}},
    )
    membership = db.memberships.find_one(
        {
            "user_id": seeded_data["user_id"],
            "organization_id": seeded_data["org_id"],
        }
    )
    permissions = list(membership.get("permissions", []))
    permissions.append("VIEW_ANALYTICS")
    db.memberships.update_one(
        {"_id": membership["_id"]},
        {"$set": {"permissions": permissions}},
    )

    allowed_id, allowed = _analytics_demo(90, editor_id=seeded_data["user_id"])
    hidden_id, hidden = _analytics_demo(91)
    db.demonstrations.insert_many([allowed, hidden])
    db.site_analytics.insert_many([_pageview(allowed_id), _pageview(hidden_id)])

    client = _client_for_user(app, seeded_data["user_id"])
    response = client.get("/admin/stats?include_past=1")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Analytics demo 90" in page
    assert "Analytics demo 91" not in page
    assert "Kaikki tilit" not in page
    assert "Yhteisöä ja ryhmää" not in page
    assert 'id="matomo-link"' not in page
    payload = client.get(
        "/admin/api/stats/summary?include_past=1"
    ).get_json()
    row_ids = {row["id"] for row in payload["analytics"]["rows"]}
    assert str(allowed_id) in row_ids
    assert str(hidden_id) not in row_ids
    assert payload["summary"]["total_users"] is None
    assert payload["summary"]["activity"] is None
    assert "Uusia käyttäjätilejä" not in page and "Ilmoitettuja mielenosoituksia" not in page
    assert client.get("/admin/api/stats/matomo-live").status_code == 403
    assert client.get("/admin/analytics/overall_24h").status_code == 403


def test_demo_analytics_detail_requires_scoped_permission(
    app, db, seeded_data
):
    db.users.update_one(
        {"_id": seeded_data["user_id"]},
        {"$set": {"role": "admin", "global_admin": False}},
    )
    membership = db.memberships.find_one(
        {
            "user_id": seeded_data["user_id"],
            "organization_id": seeded_data["org_id"],
        }
    )
    db.memberships.update_one(
        {"_id": membership["_id"]},
        {"$addToSet": {"permissions": "VIEW_ANALYTICS"}},
    )
    hidden_id, hidden = _analytics_demo(92)
    db.demonstrations.insert_one(hidden)
    db.d_analytics.insert_one({"_id": hidden_id, "analytics": {}})

    response = _client_for_user(app, seeded_data["user_id"]).get(
        f"/admin/per_demo_analytics/{hidden_id}"
    )

    assert response.status_code == 403


def test_demo_analytics_detail_shows_zero_views_for_unvisited_demo(
    db, seeded_data, admin_client
):
    demo_id = seeded_data["child_demo_id"]
    db.d_analytics.delete_many({"_id": demo_id})
    db.analytics.delete_many({"demo_id": demo_id})

    # One analytics page per demo: an unvisited demo shows zero, not a 404.
    response = admin_client.get(f"/admin/analytics/demonstration/{demo_id}")

    assert response.status_code == 200
    assert admin_client.get(
        "/admin/analytics/demonstration/6b00a7a3655dc1bdc40fffff"
    ).status_code == 404


def test_activity_uses_helsinki_dates_and_counts_each_submission_once(db):
    from datetime import timezone
    from mielenosoitukset_fi.admin.admin_bp import _registration_stats

    # Seven calendar days including 31 March span the spring clock change.
    now = datetime(2026, 3, 31, 14, tzinfo=timezone.utc)
    start = datetime(2026, 3, 24, 22, tzinfo=timezone.utc)
    demo = ObjectId()
    for i, stamp in enumerate((start - timedelta(seconds=1), start, now, now + timedelta(hours=1))):
        db.users.insert_one({"_id": ObjectId.from_datetime(stamp), "username": f"period-{i}",
                             "email": f"period-{i}@example.test"})
        db.submitters.insert_one({"demonstration_id": ObjectId(), "submitted_at": stamp})
    db.submitters.insert_many([{"demonstration_id": demo, "submitted_at": stamp} for stamp in (start, now)])
    assert _registration_stats(db, 7, now) == {"days": 7, "new_accounts": 2, "submitted_demos": 3}
    assert _registration_stats(db, 1, now) == {"days": 1, "new_accounts": 1, "submitted_demos": 2}


def test_activity_period_is_bounded_and_independent_of_views(admin_client):
    def activity(query):
        return admin_client.get("/admin/api/stats/summary?" + query).get_json()["summary"]["activity"]

    assert activity("days=bad")["days"] == activity("days=-1")["days"] == 30
    assert activity("days=90") == activity("days=90&include_past=1")
    html = admin_client.get("/admin/stats?days=7").get_data(as_text=True)
    assert 'data-period="7" aria-current="page"' in html
    assert "Uusia käyttäjätilejä" in html and "Ilmoitettuja mielenosoituksia" in html


def test_command_center_and_report_use_the_same_views(db, seeded_data, admin_client):
    from mielenosoitukset_fi.utils.site_analytics import (
        _helsinki_today,
        get_demonstration_analytics,
        get_demonstration_summary,
    )

    demo_id = seeded_data["demo_id"]
    db.demonstrations.update_one({"_id": demo_id}, {"$set": {"slug": "event-report"}})
    db.site_analytics.delete_many({})
    for age, views in [(0, 3), (6, 5), (7, 9), (200, 21), (365, 61)]:
        db.site_analytics.insert_one({
            "page_type": "demonstration",
            "resource_id": "event-report" if age else str(demo_id),
            "date": (_helsinki_today() - timedelta(days=age)).date().isoformat(),
            "hour": 12,
            "count": views,
        })
    summary = get_demonstration_summary(demo_id)
    detail = get_demonstration_analytics(demo_id, days=365)
    for key, expected in (("total", 99), ("today", 3), ("last_7d", 8)):
        assert summary[key] == detail[key] == expected

    center = admin_client.get(f"/admin/demo/command-center/{demo_id}").get_data(as_text=True)
    report = f"/admin/analytics/demonstration/{demo_id}"
    assert center.count(f'href="{report}"') == 1
    assert "<strong>99</strong>" in center
    year = admin_client.get(f"{report}?range=365").get_data(as_text=True)
    assert 'value="365" selected' in year
    assert "<strong>38</strong>" in year
    assert 'value="30" selected' in admin_client.get(f"{report}?range=366").get_data(as_text=True)


def test_command_center_hides_views_without_analytics_permission(app, db, seeded_data):
    # Editors have explicit access. Use an organization member with VIEW_DEMO only.
    db.demonstrations.update_one(
        {"_id": seeded_data["demo_id"]},
        {"$set": {"editors": [], "organizers.0.organization_id": seeded_data["org_id"]}},
    )
    db.users.update_one(
        {"_id": seeded_data["user_id"]},
        {"$set": {"role": "admin", "global_admin": False}},
    )
    client = _client_for_user(app, seeded_data["user_id"])
    demo_id = seeded_data["demo_id"]
    center = client.get(f"/admin/demo/command-center/{demo_id}")
    assert center.status_code == 200
    assert "Sivunäytöt yhteensä" not in center.get_data(as_text=True)
    assert f"/admin/analytics/demonstration/{demo_id}" not in center.get_data(as_text=True)
    assert client.get(f"/admin/analytics/demonstration/{demo_id}").status_code == 403
