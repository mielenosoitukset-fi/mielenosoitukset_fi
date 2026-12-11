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
