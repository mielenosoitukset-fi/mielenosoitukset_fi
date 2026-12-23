"""Organiser details: saved in campaign admin, shown on /keräys only when set."""

import re

import pytest


@pytest.fixture(autouse=True)
def published(db, seeded_data):
    db.campaign_settings.update_one({"_id": "public_pages"}, {"$set": {"published": True}}, upsert=True)
    yield
    db.campaign_settings.delete_many({"_id": {"$in": ["public_pages", "fundraising_organisers"]}})


def _save(admin_client, names, contact, token=None):
    page = admin_client.get("/admin/kampanja/").get_data(as_text=True)
    token = token or re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
    return admin_client.post("/admin/kampanja/organisers",
                             data={"csrf_token": token, "names": names, "contact": contact})


def test_nothing_is_rendered_until_set(client):
    page = client.get("/keräys").get_data(as_text=True)
    assert "Keräyksen järjestäjät" not in page and "Järjestäjien yhteystiedot" not in page


def test_saved_details_render_escaped(admin_client, client):
    assert _save(admin_client, "Example Person\r\n\r\n<b>Sample</b>", "info@example.test").status_code == 303
    page = client.get("/keräys").get_data(as_text=True)
    assert "Keräyksen järjestäjät" in page
    assert "<p>Example Person</p>" in page and "<p>&lt;b&gt;Sample&lt;/b&gt;</p>" in page
    assert "Järjestäjien yhteystiedot: info@example.test" in page


def test_save_requires_csrf_and_permission(admin_client, user_client, db):
    assert _save(admin_client, "Example Person", "", token="forged").status_code == 400
    response = user_client.post("/admin/kampanja/organisers", data={"names": "Example Person"})
    assert response.status_code in {302, 401, 403}
    assert db.campaign_settings.find_one({"_id": "fundraising_organisers"}) is None


def test_organisation_scoped_admin_cannot_save(user_client, db, seeded_data):
    db.memberships.update_one({"user_id": seeded_data["user_id"]},
                              {"$set": {"role": "admin", "permissions": ["KAMPANJA"]}})
    with user_client.session_transaction() as session:
        session["campaign_publication_csrf"] = "scoped-token"
    response = user_client.post("/admin/kampanja/organisers",
                                data={"csrf_token": "scoped-token", "names": "Example Person"})
    assert response.status_code == 403
    assert db.campaign_settings.find_one({"_id": "fundraising_organisers"}) is None
