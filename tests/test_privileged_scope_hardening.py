"""Developer apps never hold the privileged API scopes."""

from bson import ObjectId

from tests.conftest import _client_for_user


def test_app_scope_request_refuses_privileged_scopes(app, db, seeded_data):
    owner_id = seeded_data["user_id"]
    app_id = ObjectId()
    db.developer_apps.insert_one(
        {"_id": app_id, "owner_id": owner_id, "name": "Scope app", "client_id": "scope-app",
         "allowed_scopes": ["read"]}
    )
    client = _client_for_user(app, owner_id)
    response = client.post(
        f"/developer/apps/{app_id}/request_scopes",
        json={"scopes": ["mcp.admin"], "reason": "Need it"},
    )
    assert response.status_code != 200
    assert db.developer_apps.find_one({"_id": app_id})["allowed_scopes"] == ["read"]
    assert not any(
        "mcp.admin" in (doc.get("scopes") or [])
        for coll in ("developer_scope_requests", "developer_requests")
        for doc in db[coll].find({})
    )


def test_privileged_token_stops_working_without_full_permissions(app, db, seeded_data):
    import pytest
    from mielenosoitukset_fi.api.exceptions import ApiException
    from mielenosoitukset_fi.utils.tokens import check_token, create_token

    kept, _ = create_token(user_id=seeded_data["admin_id"], scopes=["admin"])
    lost, _ = create_token(user_id=seeded_data["user_id"], scopes=["admin"])
    plain, _ = create_token(user_id=seeded_data["user_id"], scopes=["read"])

    assert check_token(kept)["scopes"] == ["admin"]
    assert check_token(plain)["scopes"] == ["read"]
    with pytest.raises(ApiException) as error:
        check_token(lost)
    assert error.value.status_code == 403


def test_privileged_tokens_cannot_be_renewed_or_exchanged(app, seeded_data):
    from mielenosoitukset_fi.utils.tokens import create_token

    token, _ = create_token(user_id=seeded_data["admin_id"], scopes=["admin"], token_type="short")
    client = app.test_client()
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/token/renew", headers=headers).status_code == 403
    assert client.post("/api/token/long_lived", headers=headers).status_code == 403


def test_totp_accepts_only_adjacent_time_steps():
    import time
    import pyotp
    from mielenosoitukset_fi.users.models import MFAToken

    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    now = time.time()
    token = MFAToken(secret)
    assert token.verify(totp.at(now))
    assert not token.verify(totp.at(now - 150))
