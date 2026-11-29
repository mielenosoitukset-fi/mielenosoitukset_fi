"""Self-hosted SMS gateway: caps, number rules, failover, erasure, verification."""
from datetime import timedelta

import pytest
import requests
from bson import ObjectId

from mielenosoitukset_fi.utils import sms_gateway as sms
from mielenosoitukset_fi.utils.time_utils import utcnow

ENV = {
    "SMS_GATEWAY_ENABLED": "1", "SMS_HASH_PEPPER": "test-pepper",
    "SMS_GATEWAY_PHONES": "a,b",
    "SMS_GATEWAY_A_URL": "http://phone-a:8080", "SMS_GATEWAY_A_USER": "u", "SMS_GATEWAY_A_PASSWORD": "p",
    "SMS_GATEWAY_B_URL": "http://phone-b:8080", "SMS_GATEWAY_B_USER": "u", "SMS_GATEWAY_B_PASSWORD": "p",
}
NUMBER = "+358401234567"


class Reply:
    def __init__(self, status):
        self.status_code = status


def _user(db, **extra):
    doc = {"_id": ObjectId(), "username": "sms-" + str(ObjectId())[-6:], "email": "s@x.test", "confirmed": True,
           "active": True, "role": "user", "phone": {"number": NUMBER, "verified_at": utcnow()}, **extra}
    db.users.insert_one(doc)
    return doc


def test_off_by_default(db):
    user = _user(db)
    assert sms.enqueue(db, user, sms.CASE_NOTICE, "x", "k", environ={}) is None
    assert sms.deliver_pending(db, environ={})["sent"] == 0


@pytest.mark.parametrize("raw,expected", [
    ("040 123 4567", "+358401234567"), ("+358 50 1234567", "+358501234567"), ("0044123456789", None),
    ("+358 9 1234567", None), ("+46701234567", None), ("abc", None), ("", None), ("+3584012", None),
])
def test_number_rules(raw, expected):
    assert sms.normalize_number(raw, environ={}) == expected


def test_enqueue_is_idempotent_and_capped(db):
    user = _user(db)
    assert sms.enqueue(db, user, sms.CASE_NOTICE, "t", "c1", environ=ENV)
    assert sms.enqueue(db, user, sms.CASE_NOTICE, "t", "c1", environ=ENV) is None
    for i in range(2, 6):
        assert sms.enqueue(db, user, sms.CASE_NOTICE, "t", f"c{i}", environ=ENV)
    assert sms.enqueue(db, user, sms.CASE_NOTICE, "t", "c6", environ=ENV) is None


def test_no_pepper_or_unverified_queues_nothing(db):
    user = _user(db)
    assert sms.enqueue(db, user, sms.CASE_NOTICE, "t", "k", environ={**ENV, "SMS_HASH_PEPPER": ""}) is None
    other = _user(db, phone={"number": NUMBER})
    assert sms.enqueue(db, other, sms.CASE_NOTICE, "t", "k", environ=ENV) is None


def test_failover_erases_text_and_number(db):
    user = _user(db)
    row_id = sms.enqueue(db, user, sms.CASE_NOTICE, "secret text", "c", environ=ENV)
    calls = []

    def post(url, **kw):
        calls.append(url)
        if "phone-a" in url:
            raise requests.ConnectionError()
        return Reply(202)

    assert sms.deliver_pending(db, environ=ENV, post=post)["sent"] == 1
    row = db[sms.OUTBOX].find_one({"_id": row_id})
    assert row["state"] == "sent" and row["phone"] == "b"
    assert "to" not in row and "text" not in row
    assert calls == ["http://phone-a:8080/messages", "http://phone-b:8080/messages"]


def test_retry_then_fail_and_phone_cooldown(db):
    user = _user(db)
    row_id = sms.enqueue(db, user, sms.CASE_NOTICE, "t", "c", environ=ENV)
    now = utcnow()
    for step in range(5):
        sms.deliver_pending(db, environ=ENV, now=now + timedelta(minutes=30 * step), post=lambda *a, **k: Reply(500))
    row = db[sms.OUTBOX].find_one({"_id": row_id})
    assert row["state"] == "failed" and "to" not in row
    assert db[sms.PHONE_STATE].find_one({"_id": "a"})["cooldown_until"] is not None


def test_expired_message_is_never_sent(db):
    user = _user(db)
    row_id = sms.enqueue(db, user, sms.LOGIN_CODE, "123456", "c", environ=ENV)
    out = sms.deliver_pending(db, environ=ENV, now=utcnow() + timedelta(hours=1), post=lambda *a, **k: Reply(202))
    assert out["expired"] == 1 and db[sms.OUTBOX].find_one({"_id": row_id})["state"] == "expired"


def test_verification_flow(db):
    user = _user(db, phone=None)
    assert sms.start_verification(db, user, "040 1234567", environ=ENV)
    row = db[sms.OUTBOX].find_one({"purpose": sms.VERIFY})
    code = row["text"].split("vahvistuskoodi: ")[1][:6]
    assert not sms.confirm_verification(db, user, "000000", environ=ENV) or code == "000000"
    assert sms.confirm_verification(db, user, code, environ=ENV)
    saved = db.users.find_one({"_id": user["_id"]})
    assert saved["phone"]["number"] == NUMBER and "phone_pending" not in saved


def test_verification_number_cap_and_bad_number(db):
    assert not sms.start_verification(db, _user(db, phone=None), "+46701234567", environ=ENV)
    for _ in range(2):
        assert sms.start_verification(db, _user(db, phone=None), NUMBER, environ=ENV)
    assert not sms.start_verification(db, _user(db, phone=None), NUMBER, environ=ENV)


def test_login_code_never_for_privileged_accounts(db):
    assert sms.code_login_allowed(_user(db))
    assert not sms.code_login_allowed(_user(db, role="global_admin"))
    assert not sms.code_login_allowed(_user(db, global_permissions=["VIEW_CASE"]))


def test_case_notice_needs_opt_in(db):
    case = {"_id": ObjectId(), "running_num": 42}
    assert sms.notify_case_admin(db, _user(db), case, "Virheilmoitus", environ=ENV) is None
    opted = _user(db, sms_case_notices=True)
    assert sms.notify_case_admin(db, opted, case, "Virheilmoitus", environ=ENV)
    text = db[sms.OUTBOX].find_one({"user_id": opted["_id"]})["text"]
    assert "#42" in text and "Virheilmoitus" in text


LOGIN_ENV = {**ENV, "SMS_LOGIN_CODES_ENABLED": "1"}


def _sent_code(db):
    row = db[sms.OUTBOX].find({"purpose": sms.LOGIN_CODE}).sort("created_at", -1)[0]
    return row["text"].split("kirjautumiskoodi: ")[1][:6]


def test_login_code_needs_its_own_flag(db):
    user = _user(db)
    assert not sms.send_login_code(db, user, environ=ENV)
    assert sms.send_login_code(db, user, environ=LOGIN_ENV)


def test_login_code_roundtrip_single_use_and_gap(db):
    user = _user(db)
    now = utcnow()
    assert sms.send_login_code(db, user, environ=LOGIN_ENV, now=now)
    assert not sms.send_login_code(db, user, environ=LOGIN_ENV, now=now + timedelta(seconds=10))
    code = _sent_code(db)
    wrong = "000000" if code != "000000" else "111111"
    assert not sms.verify_login_code(db, user, wrong, environ=LOGIN_ENV, now=now)
    assert sms.verify_login_code(db, user, code, environ=LOGIN_ENV, now=now)
    assert not sms.verify_login_code(db, user, code, environ=LOGIN_ENV, now=now)


def test_login_code_locks_after_tries_and_expires(db):
    user = _user(db)
    now = utcnow()
    sms.send_login_code(db, user, environ=LOGIN_ENV, now=now)
    code = _sent_code(db)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(3):
        assert not sms.verify_login_code(db, user, wrong, environ=LOGIN_ENV, now=now)
    assert not sms.verify_login_code(db, user, code, environ=LOGIN_ENV, now=now)
    sms.send_login_code(db, user, environ=LOGIN_ENV, now=now + timedelta(minutes=2))
    code = _sent_code(db)
    assert not sms.verify_login_code(db, user, code, environ=LOGIN_ENV, now=now + timedelta(minutes=9))


def test_login_code_refused_for_privileged_account(db):
    for extra in ({"role": "global_admin"}, {"global_permissions": ["VIEW_CASE"]}, {"global_admin": True}):
        user = _user(db, **extra)
        assert not sms.send_login_code(db, user, environ=LOGIN_ENV)
        assert not sms.verify_login_code(db, user, "123456", environ=LOGIN_ENV)


def _mfa_check_sms(app, db, seeded_data, monkeypatch, flag, **user_fields):
    from mielenosoitukset_fi.users.models import UserMFA
    for key, value in (LOGIN_ENV if flag else {}).items():
        monkeypatch.setenv(key, value)
    uid = seeded_data["user_id"]
    UserMFA(uid).add_device()
    db.users.update_one({"_id": uid}, {"$set": {"mfa_enabled": True, "role": "user",
        "phone": {"number": NUMBER, "verified_at": utcnow()}, **user_fields}})
    reply = app.test_client().post("/users/auth/2fa_check", data={"username": "alice", "password": "UserPass1!"})
    return reply.get_json()


def test_mfa_check_offers_sms_only_when_allowed(app, db, seeded_data, monkeypatch):
    assert _mfa_check_sms(app, db, seeded_data, monkeypatch, True)["sms"] is True
    assert _mfa_check_sms(app, db, seeded_data, monkeypatch, True, global_admin=True)["sms"] is False
    assert _mfa_check_sms(app, db, seeded_data, monkeypatch, True, phone=None)["sms"] is False


def test_mfa_check_hides_sms_when_flag_off(app, db, seeded_data, monkeypatch):
    for key in LOGIN_ENV:
        monkeypatch.delenv(key, raising=False)
    assert _mfa_check_sms(app, db, seeded_data, monkeypatch, False)["sms"] is False
