"""SMS login code exceptions: Hallinto grant/end/read routes, approval page, runtime effect."""

from datetime import timedelta

import pytest
from bson import ObjectId

from mielenosoitukset_fi.admin import grant_proofs, sms_exceptions as sx
from mielenosoitukset_fi.admin.hallinto_city_grant_api import (
    AUDIENCE, org_right_attestation_message, sms_exception_attestation_message,
    sms_exception_end_attestation_message,
)
from mielenosoitukset_fi.utils import sms_gateway
from mielenosoitukset_fi.utils.time_utils import utcnow
from tests.conftest import _user_doc
from tests.test_hallinto_city_grant_api import SIGNER, _b64url, _headers, api  # noqa: F401

BASE = "/internal/hallinto/v1"
GRANT_ID = "hallinto-sms-grant-00000001"
END_ID = "hallinto-sms-end-0000000001"


class Mailbox:
    def __init__(self):
        self.sent = []

    def queue_email(self, **kwargs):
        self.sent.append(kwargs)


def _until(days=60):
    return (utcnow() + timedelta(days=days)).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def env(api, monkeypatch):
    app, client, db, _b, _d, _p, seeded, _t = api
    app.config["SMS_LOGIN_EXCEPTION_HALLINTO_ENABLED"] = True
    mailbox = Mailbox()
    monkeypatch.setattr("mielenosoitukset_fi.admin.role_bundles._email_sender", lambda: mailbox)
    uid = ObjectId()
    doc = _user_doc("smsuser", "smsuser@example.test", "Passw0rd!x", _id=uid)
    doc["phone"] = {"number": "+358401234567", "verified_at": utcnow()}
    db.users.insert_one(doc)
    return {"app": app, "client": client, "db": db, "seeded": seeded, "uid": uid, "mail": mailbox}


def _expected(env):
    return sx.expected_state(env["db"].users.find_one({"_id": env["uid"]}))


def _post(env, path, body, digest, message, action, key):
    body["authority_attestation"] = _b64url(SIGNER.sign(message(digest)))
    with env["app"].app_context():
        proof = grant_proofs.issue_proof(env["db"], actor_id=env["seeded"]["admin_id"], audience=AUDIENCE,
                                         action=action, intent_digest=digest, factor="passkey", subject=None)
    return env["client"].post(f"{BASE}{path}", json=body, headers=_headers(proof=proof, key=key))


def _grant_body(env, grant_id=GRANT_ID, **over):
    body = {"grant_id": grant_id, "exception": sx.EXCEPTION, "account_id": str(env["uid"]),
            "decision_id": "synthetic-sms", "decision_revision": 1, "reason": "Ei voi käyttää OTP-sovellusta",
            "valid_until": _until(), "expected_state": _expected(env), "authority_attestation": "x", **over}
    return body, sx.grant_digest(body)


def _grant(env, **over):
    body, digest = _grant_body(env, **over)
    return _post(env, "/sms-login-exceptions", body, digest, sms_exception_attestation_message,
                 grant_proofs.ACTION_SMS_EXCEPTION_V1, body["grant_id"])


def _end(env, kind="revoke", key=END_ID, **over):
    body = {"grant_id": GRANT_ID, "exception": sx.EXCEPTION, "kind": kind, "account_id": str(env["uid"]),
            "decision_id": "synthetic-sms-end", "decision_revision": 1, "authority_attestation": "x", **over}
    digest = sx.end_digest(body)
    return _post(env, f"/sms-login-exceptions/{body['grant_id']}/end", body, digest,
                 sms_exception_end_attestation_message, grant_proofs.ACTION_SMS_EXCEPTION_END_V1, key)


def _user(env):
    return env["db"].users.find_one({"_id": env["uid"]})


def test_routes_absent_unless_enabled(env):
    env["app"].config["SMS_LOGIN_EXCEPTION_HALLINTO_ENABLED"] = False
    assert env["client"].get(f"{BASE}/sms-login-exceptions/{env['uid']}", headers=_headers()).status_code == 404
    assert _grant(env).status_code == 404


def test_grant_writes_record_makes_login_codes_allowed_and_mails_account(env):
    assert not sms_gateway.code_login_allowed(_user(env))
    response = _grant(env)
    assert response.status_code == 200, response.get_json()
    receipt = response.get_json()
    assert receipt["status"] == "confirmed" and receipt["effective"]["status"] == "live"
    row = _user(env)["sms_login_exception"]
    assert row["grant_id"] == GRANT_ID and row["status"] == "live" and row["granted_by"] == str(env["seeded"]["admin_id"])
    assert sms_gateway.code_login_allowed(_user(env))
    assert env["mail"].sent[0]["template_name"] == "sms_exception_notification.html"
    assert env["mail"].sent[0]["recipients"] == ["smsuser@example.test"]


def test_grant_replays_and_second_live_grant_is_refused(env):
    body, digest = _grant_body(env)
    send = lambda: _post(env, "/sms-login-exceptions", dict(body), digest, sms_exception_attestation_message,  # noqa: E731
                         grant_proofs.ACTION_SMS_EXCEPTION_V1, GRANT_ID)
    first = send()
    assert send().get_json()["operation_id"] == first.get_json()["operation_id"]
    assert _grant(env, grant_id="hallinto-sms-grant-00000002").status_code == 422


@pytest.mark.parametrize("days", [91, 4000, -1])
def test_validity_is_at_most_90_days(env, days):
    body, _digest = _grant_body(env, valid_until=_until(days))
    assert sx.grant_digest(body) is None
    assert env["client"].post(f"{BASE}/sms-login-exceptions", json=body, headers=_headers(key=GRANT_ID)).status_code == 422
    assert "sms_login_exception" not in _user(env)


def test_refused_without_verified_number_for_god_and_inactive(env):
    env["db"].users.update_one({"_id": env["uid"]}, {"$unset": {"phone": ""}})
    assert _grant(env).status_code == 422
    env["db"].users.update_one({"_id": env["uid"]}, {"$set": {"phone": {"number": "+358401234567", "verified_at": utcnow()}, "role": "god"}})
    assert _grant(env, grant_id="hallinto-sms-grant-00000003").status_code == 422
    env["db"].users.update_one({"_id": env["uid"]}, {"$set": {"role": "user", "active": False}})
    assert _grant(env, grant_id="hallinto-sms-grant-00000004").status_code == 422
    assert "sms_login_exception" not in _user(env)


def test_stale_state_is_refused(env):
    assert _grant(env, expected_state="stale-state-0000000000").status_code == 409


def test_nobody_grants_or_ends_their_own(env):
    env["db"].users.update_one({"_id": env["seeded"]["admin_id"]}, {"$set": {"phone": {"number": "+358401234568", "verified_at": utcnow()}}})
    assert _grant(env, account_id=str(env["seeded"]["admin_id"]), expected_state=sx.expected_state(
        env["db"].users.find_one({"_id": env["seeded"]["admin_id"]}))).status_code == 403


def test_signatures_and_proofs_are_not_interchangeable(env):
    body, digest = _grant_body(env)
    assert _post(env, "/sms-login-exceptions", body, digest, org_right_attestation_message,
                 grant_proofs.ACTION_SMS_EXCEPTION_V1, GRANT_ID).status_code == 403
    body, digest = _grant_body(env)
    assert _post(env, "/sms-login-exceptions", body, digest, sms_exception_attestation_message,
                 grant_proofs.ACTION_SMS_EXCEPTION_END_V1, GRANT_ID).status_code == 403
    assert "sms_login_exception" not in _user(env)


@pytest.mark.parametrize("kind,status", [("revoke", "revoked"), ("freeze", "frozen")])
def test_end_stops_login_codes_at_once_and_is_idempotent(env, kind, status):
    assert _grant(env).status_code == 200
    response = _end(env, kind)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["effective"]["status"] == status
    assert _user(env)["sms_login_exception"]["status"] == status
    assert not sms_gateway.code_login_allowed(_user(env))
    assert _end(env, kind, key="hallinto-sms-end-0000000002").get_json()["effective"]["status"] == status
    assert env["mail"].sent[-1]["template_name"] == "sms_exception_notification.html"
    assert len(env["mail"].sent) == 2  # grant, one end (the second end is a no-op)


def test_grant_signature_cannot_end_and_unknown_grant_is_refused(env):
    assert _grant(env).status_code == 200
    body = {"grant_id": GRANT_ID, "exception": sx.EXCEPTION, "kind": "revoke", "account_id": str(env["uid"]),
            "decision_id": "d", "decision_revision": 1, "authority_attestation": "x"}
    assert _post(env, f"/sms-login-exceptions/{GRANT_ID}/end", dict(body), sx.end_digest(body),
                 sms_exception_attestation_message, grant_proofs.ACTION_SMS_EXCEPTION_END_V1, END_ID).status_code == 403
    assert _end(env, grant_id="hallinto-sms-grant-99999999").status_code == 422
    assert _user(env)["sms_login_exception"]["status"] == "live"


def test_new_grant_after_end_keeps_history(env):
    assert _grant(env).status_code == 200
    assert _end(env).status_code == 200
    assert _grant(env, grant_id="hallinto-sms-grant-00000005").status_code == 200
    user = _user(env)
    assert user["sms_login_exception"]["grant_id"] == "hallinto-sms-grant-00000005"
    assert user["sms_login_exception_history"][0]["status"] == "revoked"
    # Ending the old grant again never touches the newer one.
    assert _end(env, key="hallinto-sms-end-0000000003").status_code == 200
    assert _user(env)["sms_login_exception"]["status"] == "live"


def test_expiry_is_on_read(env):
    assert _grant(env).status_code == 200
    env["db"].users.update_one({"_id": env["uid"]}, {"$set": {"sms_login_exception.valid_until": utcnow() - timedelta(seconds=1)}})
    assert not sms_gateway.code_login_allowed(_user(env))
    state = env["client"].get(f"{BASE}/sms-login-exceptions/{env['uid']}", headers=_headers()).get_json()
    assert state["status"] == "expired"


def test_state_read_counts_login_sms_this_month(env):
    assert _grant(env).status_code == 200
    now = utcnow()
    for i in range(3):
        env["db"][sms_gateway.OUTBOX].insert_one({"_id": f"login_code:{i}", "user_id": env["uid"],
                                                   "purpose": sms_gateway.LOGIN_CODE, "created_at": now})
    env["db"][sms_gateway.OUTBOX].insert_one({"_id": "login_code:old", "user_id": env["uid"],
                                               "purpose": sms_gateway.LOGIN_CODE, "created_at": now - timedelta(days=70)})
    state = env["client"].get(f"{BASE}/sms-login-exceptions/{env['uid']}", headers=_headers()).get_json()
    assert state["status"] == "live" and state["sms_this_month"] == 3 and state["has_verified_number"] is True
    assert state["grant_id"] == GRANT_ID and "phone" not in str(state)
    assert env["client"].get(f"{BASE}/sms-login-exceptions/{ObjectId()}", headers=_headers()).status_code == 422


def test_state_read_needs_workload_identity(env):
    assert env["client"].get(f"{BASE}/sms-login-exceptions/{env['uid']}").status_code == 403


def test_approval_page_decodes_terms_and_returns_expected_state(env):
    import json
    from tests.test_hallinto_city_grant_api import _verifier

    terms = {k: v for k, v in _grant_body(env)[0].items() if k not in ("expected_state", "authority_attestation")}
    raw = _b64url(json.dumps(terms).encode())
    admin_client = _verifier(env["app"], env["seeded"]["admin_id"])
    page = admin_client.get("/admin/hallinto/approve", query_string={"r": raw, "state": "s" * 20})
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Tekstiviestikirjautumisen poikkeus" in html and "Ei voi käyttää OTP-sovellusta" in html
    env["app"].config["SMS_LOGIN_EXCEPTION_HALLINTO_ENABLED"] = False
    assert admin_client.get("/admin/hallinto/approve", query_string={"r": raw, "state": "s" * 20}).status_code == 400
