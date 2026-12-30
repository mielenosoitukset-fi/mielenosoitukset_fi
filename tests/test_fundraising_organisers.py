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
    assert "<li>Example Person</li>" in page and "<li>&lt;b&gt;Sample&lt;/b&gt;</li>" in page
    assert "Järjestäjien yhteystiedot:</strong>" in page
    assert 'href="mailto:info@example.test">info@example.test</a>' in page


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


def test_only_clear_addresses_and_numbers_become_links():
    from mielenosoitukset_fi.utils.fundraising_organisers import contact_parts

    assert contact_parts("a@example.test tai +358 40 000 0000, ma 2027-02-15") == [
        ("a@example.test", "mailto:a@example.test"), (" tai ", ""),
        ("+358 40 000 0000", "tel:+358400000000"), (", ma 2027-02-15", ""),
    ]
    assert contact_parts("javascript:alert(1)") == [("javascript:alert(1)", "")]


def test_only_whole_addresses_and_numbers_are_linked():
    from mielenosoitukset_fi.utils.fundraising_organisers import contact_parts

    cases = [
        ("040 123 4567", ["tel:0401234567"]),
        ("Puh. 040-1234567.", ["tel:0401234567"]),
        ("+358 40 000 0000", ["tel:+358400000000"]),
        ("+358401234567", ["tel:+358401234567"]),
        ("09 310 1234", ["tel:093101234"]),
        ("a@example.test, 040 123 4567", ["mailto:a@example.test", "tel:0401234567"]),
        ("a@example.test 040 123 4567", ["mailto:a@example.test", "tel:0401234567"]),
        ("<a@example.test>.", ["mailto:a@example.test"]),
        ("040 123 4567 9-17", []),
        ("040 123 4567 24 h", []),
        ("040 123 4567 050 765 4321", []),
        ("040 123 4567 112", []),
        ("24 h 040 123 4567", []),
        ("(040) 123 4567", []),
        ("2027-02-15", []),
        ("m\xe4kinen@example.fi", []),
        ("o'brien@example.fi", []),
        ("a@example.fi-liitto", []),
        ("javascript:alert(1)", []),
    ]
    for contact, links in cases:
        parts = contact_parts(contact)
        assert [href for _, href in parts if href] == links, contact
        assert "".join(part for part, _ in parts) == contact


def test_unreadable_details_hide_the_form(admin_client, monkeypatch):
    from pymongo.collection import Collection
    from pymongo.errors import PyMongoError

    original = Collection.find_one

    def failing(self, query=None, *args, **kwargs):
        if self.name == "campaign_settings" and query == {"_id": "fundraising_organisers"}:
            raise PyMongoError("unavailable")
        return original(self, query, *args, **kwargs)

    monkeypatch.setattr(Collection, "find_one", failing)
    page = admin_client.get("/admin/kampanja/").get_data(as_text=True)
    assert "Järjestäjien tietoja ei voitu lukea." in page
    assert 'id="organiserNames"' not in page
    admin_client.get("/set_language/en")
    english = admin_client.get("/admin/kampanja/").get_data(as_text=True)
    assert "Reload the page" not in english.split("admin-organisers-error")[1].split("</section>")[0]


def test_audit_trail_does_not_store_the_organiser_values(admin_client, db):
    assert _save(admin_client, "Example Person", "info@example.test").status_code == 303

    events = list(db.audit_events.find({"collection": "campaign_settings",
                                        "doc_ids": "fundraising_organisers"}))
    assert events
    change = events[-1]["change"][0]["$set"]
    assert change["names"] == change["contact"] == "[henkil\xf6tieto]"
    assert change["updated_by"]
    for collection in ("audit_events", "admin_logs"):
        stored = str(list(db[collection].find()))
        assert "Example Person" not in stored and "info@example.test" not in stored


@pytest.mark.parametrize("command_name, command", [
    ("insert", {"insert": "campaign_settings",
                "documents": [{"_id": "x", "names": "Example Person", "contact": "info@example.test"}]}),
    ("update", {"update": "campaign_settings",
                "updates": [{"q": {"_id": "x"},
                             "u": {"$set": {"names": "Example Person", "contact": "info@example.test"}}}]}),
    ("findAndModify", {"findAndModify": "campaign_settings", "query": {"_id": "x"},
                       "update": {"$set": {"names": "Example Person", "contact": "info@example.test"}}}),
])
def test_every_write_command_masks_the_organiser_values(command_name, command):
    from mielenosoitukset_fi.utils.audit_trail import describe_command

    text = str(describe_command(command_name, command))
    assert "Example Person" not in text and "info@example.test" not in text
    assert "[henkil\xf6tieto]" in text


def test_names_in_other_collections_are_still_recorded():
    from mielenosoitukset_fi.utils.audit_trail import describe_command

    body = describe_command("update", {"update": "organizations",
                                       "updates": [{"q": {"_id": 1}, "u": {"$set": {"names": "Example"}}}]})
    assert body["change"][0]["$set"]["names"] == "Example"
