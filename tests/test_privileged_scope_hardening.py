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
