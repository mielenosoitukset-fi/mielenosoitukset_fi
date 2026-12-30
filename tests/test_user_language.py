"""A signed-in person's language switch is saved, and the save is audited."""

from bson import ObjectId

from mielenosoitukset_fi.utils import audit_trail
from mielenosoitukset_fi.utils.user_language import remember_language


class _Result:
    def __init__(self, modified):
        self.modified_count = modified


class _Users:
    def __init__(self, stored=None):
        self.stored = stored
        self.calls = []

    def update_one(self, flt, update):
        self.calls.append((flt, update))
        language = update["$set"]["language"]
        changed = self.stored != language
        if changed:
            self.stored = language
        return _Result(1 if changed else 0)


def test_remember_language_sets_the_language_once():
    users = _Users()
    user_id = ObjectId()

    assert remember_language(users, user_id, "en") is True
    assert users.stored == "en"
    assert remember_language(users, user_id, "en") is False
    flt, update = users.calls[0]
    assert flt == {"_id": user_id, "language": {"$ne": "en"}}
    assert update == {"$set": {"language": "en"}}


def test_remember_language_ignores_empty_input():
    users = _Users()

    assert remember_language(users, None, "en") is False
    assert remember_language(users, ObjectId(), "") is False
    assert users.calls == []


def test_the_language_write_is_recorded_by_the_audit_trail():
    user_id = ObjectId()
    command = {
        "update": "users",
        "updates": [
            {"q": {"_id": user_id, "language": {"$ne": "en"}}, "u": {"$set": {"language": "en"}}}
        ],
    }

    event = audit_trail.describe_command("update", command)

    assert event is not None
    assert event["collection"] == "users"
    assert event["op"] == "update"


def test_signed_in_switch_saves_language(app, db, user_client, seeded_data):
    app.config.update(
        BABEL_SUPPORTED_LOCALES=["fi", "en"],
        BABEL_PUBLIC_LOCALES=["fi", "en"],
    )

    response = user_client.get("/set_language/en")

    assert response.status_code == 302
    assert db.users.find_one({"_id": seeded_data["user_id"]})["language"] == "en"


def test_unpublished_language_is_not_saved(app, db, user_client, seeded_data):
    app.config.update(
        BABEL_SUPPORTED_LOCALES=["fi", "en"],
        BABEL_PUBLIC_LOCALES=["fi"],
    )

    user_client.get("/set_language/en")

    assert db.users.find_one({"_id": seeded_data["user_id"]}).get("language") != "en"


def test_anonymous_switch_saves_nothing(app, db, client):
    app.config.update(
        BABEL_SUPPORTED_LOCALES=["fi", "en"],
        BABEL_PUBLIC_LOCALES=["fi", "en"],
    )
    before = db.users.count_documents({"language": "en"})

    client.get("/set_language/en")

    assert db.users.count_documents({"language": "en"}) == before
