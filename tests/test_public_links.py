"""Links to occurrences of a public series point at the series page directly."""

from bson import ObjectId

from mielenosoitukset_fi.utils import demo_cancellation
from mielenosoitukset_fi.utils.public_links import occurrence_page_url


def _series(db, **fields):
    parent_id = ObjectId()
    db.recu_demos.insert_one({"_id": parent_id, "approved": True, "title": "Weekly", **fields})
    return parent_id


def test_occurrence_of_public_series_links_to_series_page(app, db):
    parent_id = _series(db)
    with app.test_request_context():
        assert occurrence_page_url({"_id": ObjectId(), "slug": "weekly-1", "parent": parent_id}, db) == (
            f"/demonstration/{parent_id}/children?occurrence=weekly-1"
        )
        assert occurrence_page_url({"_id": ObjectId(), "slug": "weekly-1", "parent": str(parent_id)}, db, external=True) == (
            f"http://localhost/demonstration/{parent_id}/children?occurrence=weekly-1"
        )


def test_slug_outside_the_identifier_rule_uses_the_id(app, db):
    parent_id = _series(db)
    demo_id = ObjectId()
    with app.test_request_context():
        assert occurrence_page_url({"_id": demo_id, "slug": "ääni ja kuva", "parent": parent_id}, db) == (
            f"/demonstration/{parent_id}/children?occurrence={demo_id}"
        )
        assert occurrence_page_url({"_id": demo_id, "parent": parent_id}, db).endswith(f"occurrence={demo_id}")


def test_private_missing_or_no_series_keeps_the_detail_page(app, db):
    hidden = _series(db, hide=True)
    with app.test_request_context():
        assert occurrence_page_url({"_id": ObjectId(), "slug": "a", "parent": hidden}, db) is None
        assert occurrence_page_url({"_id": ObjectId(), "slug": "b", "parent": ObjectId()}, db) is None
        assert occurrence_page_url({"_id": ObjectId(), "slug": "c", "parent": "not-an-id"}, db) is None
        assert occurrence_page_url({"_id": ObjectId(), "slug": "d"}, db) is None


def test_series_follower_notification_links_to_series_page(app, db, monkeypatch):
    parent_id = _series(db)
    demo_id = ObjectId()
    db.demonstrations.insert_one({"_id": demo_id, "title": "Viikkomielenosoitus", "slug": "viikko-3",
                                  "parent": parent_id, "approved": True, "date": "2026-12-20", "city": "Helsinki"})
    follower_id = ObjectId()
    db.users.insert_one({"_id": follower_id, "followed_recurring_demos": [str(parent_id)]})
    links = []
    monkeypatch.setattr(demo_cancellation, "create_notification",
                        lambda user_id, kind, payload, link: links.append((user_id, kind, link)))
    with app.test_request_context():
        demo_cancellation.trigger_cancellation_notifications({"_id": demo_id}, "cancelled")
    assert (follower_id, "recurring_demo_update",
            f"http://localhost/demonstration/{parent_id}/children?occurrence=viikko-3") in links


def test_public_demo_path_works_outside_a_request(db):
    from mielenosoitukset_fi.utils.public_links import public_demo_path

    parent_id = _series(db)
    hidden = _series(db, hide=True)
    demo_id = ObjectId()
    assert public_demo_path({"_id": demo_id, "slug": "weekly-2", "parent": parent_id}, db) == (
        f"/demonstration/{parent_id}/children?occurrence=weekly-2")
    assert public_demo_path({"_id": demo_id, "slug": "ääni ja kuva", "parent": parent_id}, db) == (
        f"/demonstration/{parent_id}/children?occurrence={demo_id}")
    assert public_demo_path({"_id": demo_id, "slug": "a", "parent": hidden}, db) == f"/demonstration/{demo_id}"
    assert public_demo_path({"_id": demo_id, "slug": "standalone"}, db) == f"/demonstration/{demo_id}"


def test_reminder_email_links_to_the_series_page(app):
    parent_id, demo_id = ObjectId(), ObjectId()
    with app.test_request_context():
        template = app.jinja_env.get_template("emails/demo_reminder.html")
        series = template.render(title="T", date="2026-12-20", stage="day_of", demo_id=str(demo_id),
                                 demo_path=f"/demonstration/{parent_id}/children?occurrence=viikko-3")
        queued_before = template.render(title="T", date="2026-12-20", stage="day_of", demo_id=str(demo_id))
    assert f'href="https://mielenosoitukset.fi/demonstration/{parent_id}/children?occurrence=viikko-3"' in series
    assert f'href="https://mielenosoitukset.fi/demonstration/{demo_id}"' in queued_before


def test_failed_series_lookup_keeps_an_absolute_link(app, db, monkeypatch):
    demo_id = ObjectId()
    db.demonstrations.insert_one({"_id": demo_id, "title": "Viikkomielenosoitus", "slug": "viikko-4",
                                  "parent": _series(db), "approved": True, "date": "2026-12-20", "city": "Helsinki"})

    def broken(*args, **kwargs):
        raise RuntimeError("database unavailable")

    links = []
    monkeypatch.setattr(demo_cancellation, "occurrence_page_url", broken)
    monkeypatch.setattr(demo_cancellation, "create_notification",
                        lambda user_id, kind, payload, link: links.append(link))
    follower_id = ObjectId()
    db.users.insert_one({"_id": follower_id, "followed_recurring_demos": [str(db.demonstrations.find_one({"_id": demo_id})["parent"])]})
    with app.test_request_context():
        demo_cancellation.trigger_cancellation_notifications({"_id": demo_id}, "cancelled")
    assert links and all(link.startswith("http://localhost/") and str(demo_id) in link for link in links)
