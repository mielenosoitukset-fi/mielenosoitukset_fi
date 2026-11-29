"""Issue #387: an invitation to an address without an account creates it on acceptance."""

import importlib
from datetime import timedelta

import pytest
from bson import ObjectId

from mielenosoitukset_fi.utils import invite_tokens
from mielenosoitukset_fi.utils.time_utils import utcnow
from tests.conftest import _client_for_user
from tests.test_org_invite_roles import _invitee, _member_of

admin_org_bp = importlib.import_module("mielenosoitukset_fi.admin.admin_org_bp")

EMAIL = "newcomer@example.test"
PASSWORD = "Sup3r-Secret-Pass!"


class Mailbox:
    def __init__(self):
        self.sent = []

    def queue_email(self, **kwargs):
        self.sent.append(kwargs)


@pytest.fixture
def on(app):
    app.config["ORG_INVITE_ACCOUNT_CREATION_ENABLED"] = True
    yield app
    app.config["ORG_INVITE_ACCOUNT_CREATION_ENABLED"] = False


@pytest.fixture
def on_with_role(on):
    on.config["ORG_ADMIN_ROLE_ENABLED"] = True
    yield on
    on.config["ORG_ADMIN_ROLE_ENABLED"] = False


def _stored(db, org_id, email=EMAIL, role=None, **overrides):
    invitation, token = invite_tokens.new_invitation(email, ObjectId())
    if role:
        invitation.update({"role": role, "role_granted_by": ObjectId()})
    invitation.update(overrides)
    db.organizations.update_one({"_id": org_id}, {"$set": {"invitations": [invitation]}})
    return invitation, token


def _inviter(app, db, org_id):
    actor = _member_of(db, org_id, "admin", ["INVITE_TO_ORGANIZATION", "EDIT_ORGANIZATION"])
    return _client_for_user(app, actor)


def _register(client, email=EMAIL, username="newcomer"):
    return client.post("/users/auth/register", data={
        "username": username, "email": email, "password": PASSWORD, "password_confirm": PASSWORD,
    })


def test_invite_to_new_email_sends_token_link_and_stores_only_the_hash(on, db, seeded_data, monkeypatch):
    org_id = seeded_data["org_id"]
    db.organizations.update_one({"_id": org_id}, {"$set": {"invitations": []}})
    mailbox = Mailbox()
    monkeypatch.setattr(admin_org_bp, "email_sender", mailbox)
    errors = []
    monkeypatch.setattr(admin_org_bp.logger, "error", lambda message, *a, **k: errors.append(message))
    client = _inviter(on, db, org_id)
    response = client.post("/admin/organization/invite", data={"organization_id": str(org_id), "invitee_email": EMAIL})
    with client.session_transaction() as browser_session:
        flashes = browser_session.get("_flashes")
    assert not errors, errors
    assert mailbox.sent, (response.status_code, response.headers.get("Location"), flashes, db.organizations.find_one({"_id": org_id}).get("invitations"))
    (invitation,) = db.organizations.find_one({"_id": org_id})["invitations"]
    (mail,) = mailbox.sent
    link = mail["context"]["invite_url"]
    token = link.rsplit("/", 1)[1]
    assert f"/users/orgs/join/{org_id}/" in link and mail["context"]["new_account"] is True
    assert invitation["token_hash"] == invite_tokens.hash_token(token)
    assert token not in str(invitation)
    assert invitation["expires_at"] > utcnow()
    assert db.users.count_documents({"email_canonical": EMAIL}) == 0


def test_invite_to_existing_account_keeps_the_old_link(on, db, seeded_data, monkeypatch):
    org_id = seeded_data["org_id"]
    db.organizations.update_one({"_id": org_id}, {"$set": {"invitations": []}})
    _invitee(db, EMAIL)
    mailbox = Mailbox()
    monkeypatch.setattr(admin_org_bp, "email_sender", mailbox)
    errors = []
    monkeypatch.setattr(admin_org_bp.logger, "error", lambda message, *a, **k: errors.append(message))
    client = _inviter(on, db, org_id)
    response = client.post("/admin/organization/invite", data={"organization_id": str(org_id), "invitee_email": EMAIL})
    with client.session_transaction() as browser_session:
        flashes = browser_session.get("_flashes")
    assert not errors, errors
    assert mailbox.sent, (response.status_code, response.headers.get("Location"), flashes, db.organizations.find_one({"_id": org_id}).get("invitations"))
    assert db.organizations.find_one({"_id": org_id})["invitations"] == [EMAIL]
    assert "accept_invite" in mailbox.sent[0]["context"]["invite_url"]
    assert mailbox.sent[0]["context"]["new_account"] is False


def test_flag_off_keeps_legacy_invitation(app, db, seeded_data, monkeypatch):
    org_id = seeded_data["org_id"]
    db.organizations.update_one({"_id": org_id}, {"$set": {"invitations": []}})
    monkeypatch.setattr(admin_org_bp, "email_sender", Mailbox())
    response = _inviter(app, db, org_id).post("/admin/organization/invite", data={"organization_id": str(org_id), "invitee_email": EMAIL})
    assert response.status_code == 302
    assert db.organizations.find_one({"_id": org_id})["invitations"] == [EMAIL]
    invitation, token = invite_tokens.new_invitation(EMAIL, None)
    db.organizations.update_one({"_id": org_id}, {"$set": {"invitations": [invitation]}})
    assert app.test_client().get(f"/users/orgs/join/{org_id}/{token}").status_code == 404


def test_register_and_join_in_one_flow(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    _, token = _stored(db, org_id)
    client = on.test_client()
    landing = client.get(f"/users/orgs/join/{org_id}/{token}")
    assert landing.status_code == 302 and landing.headers["Location"].endswith("/users/auth/register")
    assert db.users.count_documents({"email_canonical": EMAIL}) == 0  # nothing before the invitee acts
    started = utcnow()
    assert _register(client).status_code == 302
    user = db.users.find_one({"email_canonical": EMAIL})
    assert user["confirmed"] is True and user["role"] == "user"
    membership = db.memberships.find_one({"user_id": user["_id"], "organization_id": org_id})
    assert membership["role"] == "member"
    assert db.organizations.find_one({"_id": org_id})["invitations"] == []
    # Audit rows for the account, the invitation and the membership.
    collections = {event["collection"] for event in db.audit_events.find({"at": {"$gte": started - timedelta(seconds=5)}})}
    assert {"users", "organizations", "memberships"} <= collections


def test_invited_admin_role_makes_org_admin_only_through_membership(on_with_role, db, seeded_data):
    org_id = seeded_data["org_id"]
    _, token = _stored(db, org_id, role="admin")
    client = on_with_role.test_client()
    client.get(f"/users/orgs/join/{org_id}/{token}")
    _register(client)
    user = db.users.find_one({"email_canonical": EMAIL})
    assert db.memberships.find_one({"user_id": user["_id"], "organization_id": org_id})["role"] == "admin"
    assert user["role"] == "org_admin"


def test_role_without_role_check_joins_as_member(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    invitation, token = _stored(db, org_id, role="owner")
    db.organizations.update_one({"_id": org_id}, {"$unset": {"invitations.0.role_granted_by": ""}})
    client = on.test_client()
    client.get(f"/users/orgs/join/{org_id}/{token}")
    _register(client)
    user = db.users.find_one({"email_canonical": EMAIL})
    assert db.memberships.find_one({"user_id": user["_id"]})["role"] == "member"


def test_link_works_once(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    _, token = _stored(db, org_id)
    first = on.test_client()
    first.get(f"/users/orgs/join/{org_id}/{token}")
    _register(first)
    second = on.test_client()
    response = second.get(f"/users/orgs/join/{org_id}/{token}")
    assert response.headers["Location"].endswith("/")  # sent home, no registration claim
    with second.session_transaction() as browser_session:
        assert "org_invite_claim" not in browser_session
    assert db.users.count_documents({"email_canonical": EMAIL}) == 1


def test_claim_cannot_be_spent_twice(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    _, token = _stored(db, org_id)
    a, b = on.test_client(), on.test_client()
    a.get(f"/users/orgs/join/{org_id}/{token}")
    b.get(f"/users/orgs/join/{org_id}/{token}")
    _register(a)
    _register(b, username="newcomer2")
    assert db.users.count_documents({"email_canonical": EMAIL}) == 1
    assert db.memberships.count_documents({"organization_id": org_id, "user_id": db.users.find_one({"email_canonical": EMAIL})["_id"]}) == 1


def test_expired_link_is_rejected(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    _, token = _stored(db, org_id, expires_at=utcnow() - timedelta(minutes=1))
    client = on.test_client()
    client.get(f"/users/orgs/join/{org_id}/{token}")
    with client.session_transaction() as browser_session:
        assert "org_invite_claim" not in browser_session
    assert db.organizations.find_one({"_id": org_id})["invitations"] != []


def test_wrong_token_is_rejected(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    _stored(db, org_id)
    client = on.test_client()
    client.get(f"/users/orgs/join/{org_id}/{invite_tokens.new_token()}")
    with client.session_transaction() as browser_session:
        assert "org_invite_claim" not in browser_session


def test_wrong_email_creates_nothing_and_keeps_the_invitation(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    _, token = _stored(db, org_id)
    client = on.test_client()
    client.get(f"/users/orgs/join/{org_id}/{token}")
    _register(client, email="someone-else@example.test")
    assert db.users.count_documents({"email_canonical": "someone-else@example.test"}) == 0
    assert len(db.organizations.find_one({"_id": org_id})["invitations"]) == 1
    # The right address still works afterwards.
    _register(client)
    assert db.users.count_documents({"email_canonical": EMAIL}) == 1


def test_signed_in_as_another_account_is_turned_away(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    _, token = _stored(db, org_id)
    other = _invitee(db, "other@example.test")
    client = _client_for_user(on, other)
    client.get(f"/users/orgs/join/{org_id}/{token}")
    with client.session_transaction() as browser_session:
        assert "org_invite_claim" not in browser_session


def test_existing_account_is_sent_to_login(on, db, seeded_data):
    org_id = seeded_data["org_id"]
    _, token = _stored(db, org_id)
    _invitee(db, EMAIL)
    response = on.test_client().get(f"/users/orgs/join/{org_id}/{token}")
    assert "/users/auth/login" in response.headers["Location"]
