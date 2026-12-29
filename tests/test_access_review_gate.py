"""A holder can answer an overdue review, without that answer conferring access."""

import re
from datetime import datetime, timedelta

import pytest

from mielenosoitukset_fi.users.models import User
from mielenosoitukset_fi.utils import access_review
from tests.conftest import _client_for_user
from tests.test_passkeys_webauthn import _passkey_login, _registered_key, wapp  # noqa: F401


PAGE = "/ylla-vastaus"


def _overdue(app, db, uid):
    app.config["ACCESS_REVIEW_ENFORCE"] = True
    deadline = datetime(2025, 12, 31, 22)
    db.users.update_one({"_id": uid}, {"$set": {
        "role": "city_admin", "global_admin": True, "global_permissions": ["VIEW_LOGS"],
        "access_review": {"required": True, "deadline": deadline, "holds": ["Kaupunkiylläpitäjä", "Pääkäyttäjä"]},
    }})


@pytest.fixture
def holder(app, db, seeded_data):
    uid = seeded_data["user_id"]
    # Establish the session before the review is stamped.
    client = _client_for_user(app, uid)
    _overdue(app, db, uid)
    return client


def _proof(page):
    assert page.status_code == 200 and "no-store" in page.headers["Cache-Control"]
    return re.search(r'name="csrf_token" value="([^"]+)"', page.get_data(as_text=True))[1]


def test_gate_on_new_and_existing_sessions(app, db, holder, seeded_data):
    anon = app.test_client()
    assert anon.get(PAGE).status_code == 302
    assert anon.get("/").location != PAGE
    login = anon.post("/users/auth/login?next=/city/Helsinki", data={
        "username": seeded_data["user_username"], "password": "UserPass1!",
    })
    assert login.location == PAGE
    for target in ["/", "/users/profile/", "/admin/stats"]:
        response = holder.get(target)
        assert response.status_code == 303 and response.location == PAGE
    api = holder.post("/api/admin/demo/123456789012345678901234/approve")
    assert api.status_code == 428 and api.get_json()["redirect"] == PAGE
    assert holder.get("/api/session").status_code == 200
    assert holder.get("/users/auth/logout").status_code == 200
    assert holder.get("/static/css/access_review_reply.css").status_code == 200
    doc = db.users.find_one({"_id": seeded_data["user_id"]})
    assert "contact" not in doc["access_review"]
    app.config["ACCESS_REVIEW_ENFORCE"] = False
    assert holder.get("/").location != PAGE
    app.config.update(ACCESS_REVIEW_ENFORCE=True, ACCESS_REVIEW_PROTECTED=[str(doc["_id"])])
    assert holder.get("/").location != PAGE


def test_passkey_login_lands_on_question(wapp, db, seeded_data):
    key, credential = _registered_key(wapp, seeded_data)
    _overdue(wapp, db, seeded_data["user_id"])
    result = _passkey_login(wapp.test_client(), key, credential, next="/city/Helsinki")
    assert result.status_code == 200 and result.get_json()["redirect"] == PAGE


def test_gate_rejects_cross_session_and_old_round(app, db, holder, seeded_data):
    uid = seeded_data["user_id"]
    proof = _proof(holder.get(PAGE))
    form = {"situation": "needs", "csrf_token": proof}
    assert holder.post(PAGE, data={"situation": "needs"}).status_code == 409
    assert _client_for_user(app, uid).post(PAGE, data=form).status_code == 409
    db.users.update_one({"_id": uid}, {"$set": {"access_review.deadline": datetime(2025, 6, 30, 21)}})
    assert holder.post(PAGE, data=form).status_code == 409
    assert "contact" not in db.users.find_one({"_id": uid})["access_review"]


def test_holder_can_correct_without_reactivation(app, db, holder, seeded_data):
    uid = seeded_data["user_id"]
    proof = _proof(holder.get(PAGE))
    form = {"situation": "partial", "note": "Vain kaupunki", "csrf_token": proof}
    bad = holder.post(PAGE, data=form)
    assert bad.status_code == 400 and "Vain kaupunki" in bad.get_data(as_text=True)
    response = holder.post(PAGE, data={**form, "roles": ["city_admin"]})
    assert response.status_code == 200 and "rajataan" in response.get_data(as_text=True)
    edit = holder.get(PAGE).get_data(as_text=True)
    assert "Vain kaupunki" in edit and "jäljellä olevat oikeudet" in edit
    assert "chat-open-btn" not in edit
    original = db.users.find_one({"_id": uid})["access_review"]["contact"]
    assert original["via"] == "login" and original["roles"] == ["city_admin"]
    assert holder.get("/").location != PAGE
    assert holder.post(PAGE, data={"situation": "give_up", "csrf_token": proof}).status_code == 409
    for answer, text, expected in [("needs", "hyväksynyt", "keep"), ("give_up", "pysyvät poissa", "drop")]:
        result = holder.post(PAGE, data={"situation": answer, "csrf_token": _proof(holder.get(PAGE))})
        assert result.status_code == 200 and text in result.get_data(as_text=True)
        doc = db.users.find_one({"_id": uid})
        assert doc["access_review"]["contact"]["reply"] == expected
        with app.app_context():
            assert User.from_db(doc).access_lapsed and not User.from_db(doc).global_admin


def test_link_answer_ends_prompt_but_cannot_overwrite_newer_reply(app, holder, db, seeded_data):
    uid = seeded_data["user_id"]
    with app.app_context():
        link = PAGE + "/" + access_review.reply_token(db.users.find_one({"_id": uid}))
    anonymous = app.test_client()
    proof = _proof(anonymous.get(link))
    assert anonymous.post(link, data={"csrf_token": proof, "situation": "needs"}).status_code == 200
    assert holder.get("/").location != PAGE
    assert anonymous.post(link, data={"csrf_token": proof, "situation": "give_up"}).status_code == 409
    assert db.users.find_one({"_id": uid})["access_review"]["contact"]["reply"] == "keep"


def test_forced_change_first_and_no_prompt_for_removed_or_timely_answer(holder, db, seeded_data):
    uid = seeded_data["user_id"]
    db.users.update_one({"_id": uid}, {"$set": {"forced_pwd_reset": True}})
    assert holder.get("/").location.startswith("/users/auth/")
    deadline = db.users.find_one({"_id": uid})["access_review"]["deadline"]
    db.users.update_one({"_id": uid}, {"$set": {
        "forced_pwd_reset": False,
        "access_review.contact": {"round": deadline, "reply": "keep", "reply_at": deadline - timedelta(days=1)},
    }})
    assert holder.get("/").location != PAGE
    db.users.update_one({"_id": uid}, {"$unset": {"access_review.contact": ""}, "$set": {
        "role": "user", "global_admin": False, "global_permissions": [],
    }})
    assert holder.get("/").location != PAGE
