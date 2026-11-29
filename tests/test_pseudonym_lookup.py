"""The pseudonym lookup finds old records by IP or email, is global admin only and audit-logged (#596)."""
from datetime import datetime, timedelta, timezone

import pytest

MARK = {"seeded_by": "pseudonym-lookup-test"}
PEPPER = "lookup-pepper-" + "y" * 32


@pytest.fixture(autouse=True)
def _pepper(monkeypatch):
    monkeypatch.setenv("PSEUDONYM_PEPPER", PEPPER)


def _post(client, value):
    with client.session_transaction() as sess:
        sess["governance_csrf_token"] = "tok"
    return client.post("/admin/pseudonym-lookup", data={"value": value, "csrf_token": "tok"})


def test_lookup_finds_raw_and_pseudonymised_rows_and_is_logged(admin_client, db):
    from mielenosoitukset_fi.utils import pseudonym

    old = datetime.now(timezone.utc) - timedelta(days=500)
    db.login_logs.delete_many(MARK)
    db.malicious_reports.delete_many(MARK)
    db.login_logs.insert_one({**MARK, "timestamp": old, "ip": "9.8.7.0/24", "ip_token": pseudonym.token("ip", "9.8.7.6")})
    db.malicious_reports.insert_one({**MARK, "reported_at": datetime.now(timezone.utc), "ip": "9.8.7.6"})
    before = db.admin_logs.count_documents({})
    try:
        body = _post(admin_client, "9.8.7.6").get_data(as_text=True)
        assert "login_logs" in body and "malicious_reports" in body
        assert db.admin_logs.count_documents({}) > before
        entry = db.admin_logs.find_one(sort=[("_id", -1)])
        assert "9.8.7.6" not in str(entry)  # the raw value is never logged
    finally:
        db.login_logs.delete_many(MARK)
        db.malicious_reports.delete_many(MARK)


def test_lookup_rejects_junk_and_missing_csrf(admin_client):
    assert "kelvollinen" in _post(admin_client, "not an ip").get_data(as_text=True)
    assert admin_client.post("/admin/pseudonym-lookup", data={"value": "1.2.3.4"}).status_code == 400


def test_other_users_cannot_use_it(user_client):
    response = user_client.get("/admin/pseudonym-lookup")
    assert response.status_code in (302, 401, 403)
