"""Moderator rules: versions, conflict handling, case links, permissions."""
import pytest

from mielenosoitukset_fi.utils import case_reasons, moderation_rules as rules


def test_create_update_and_history(db):
    rules.create_rule(db, "no-hate", "Ei vihapuhetta", "Teksti yksi", "Ensimmäinen versio", "olivia")
    rules.update_rule(db, "no-hate", "Ei vihapuhetta", "Teksti kaksi", "Tarkennus", "olivia", 1)
    rule = rules.get_rule(db, "no-hate")
    assert rule["version"] == 2 and rule["body"] == "Teksti kaksi"
    assert [v["version"] for v in rules.versions(db, "no-hate")] == [2, 1]
    assert rules.get_version(db, "no-hate", 1)["body"] == "Teksti yksi"
    diff = rules.diff_lines("a\nb", "a\nc")
    assert {"kind": "del", "text": "b"} in diff and {"kind": "add", "text": "c"} in diff


def test_validation_and_conflict(db):
    with pytest.raises(rules.RuleError):
        rules.create_rule(db, "Bad Slug", "T", "B", "n", "u")
    with pytest.raises(rules.RuleError):
        rules.create_rule(db, "ok-slug", "T", "B", "", "u")
    rules.create_rule(db, "ok-slug", "T", "B", "n", "u")
    with pytest.raises(rules.RuleConflict):
        rules.create_rule(db, "ok-slug", "T", "B", "n", "u")
    with pytest.raises(rules.RuleConflict):
        rules.update_rule(db, "ok-slug", "T", "B2", "n", "u", 5)
    with pytest.raises(rules.RuleError):
        rules.update_rule(db, "ok-slug", "T", "B", "n", "u", 1)


def test_reason_links_rule_version(db):
    rules.create_rule(db, "spam-rule", "Roskaposti", "x", "n", "u")
    meta, _schema = case_reasons.parse_reason(
        {"reason_key": "spam", "rule_slug": "spam-rule"}, case_reasons.CLOSE_KEYS, db)
    assert meta["rule"] == {"slug": "spam-rule", "title": "Roskaposti", "version": 1}
        with pytest.raises(case_reasons.ReasonError):
        case_reasons.parse_reason(
            {"reason_key": "spam", "rule_slug": "missing"}, case_reasons.CLOSE_KEYS, db)


def test_pages_and_permissions(app, admin_client, user_client, client):
    assert client.get("/admin/moderaattoriohjeet/").status_code in (302, 401, 403)
    assert user_client.get("/admin/moderaattoriohjeet/").status_code in (302, 403)
    assert admin_client.get("/admin/moderaattoriohjeet/").status_code == 200
    assert admin_client.get("/admin/moderaattoriohjeet/uusi").status_code == 200
    assert admin_client.get("/admin/moderaattoriohjeet/ei-ole/").status_code == 404


def test_edit_flow_requires_csrf(app, db, admin_client):
    rules.create_rule(db, "flow", "Otsikko", "Teksti", "n", "u")
    url = "/admin/moderaattoriohjeet/flow/muokkaa"
    data = {"title": "Otsikko", "body": "Uusi", "note": "muutos", "version": "1"}
    assert admin_client.post(url, data=data).status_code == 403
    admin_client.get(url)
    with admin_client.session_transaction() as sess:
        data["csrf_token"] = sess["governance_csrf_token"]
    assert admin_client.post(url, data=data).status_code == 303
    assert rules.get_rule(db, "flow")["version"] == 2
    assert admin_client.get("/admin/moderaattoriohjeet/flow/historia?a=1&b=2").status_code == 200
    assert admin_client.get("/admin/moderaattoriohjeet/flow/v/1").status_code == 200


def test_org_scope_user_cannot_attach_rule(db):
    rules.create_rule(db, "internal", "Sisäinen", "x", "n", "u")
    with pytest.raises(case_reasons.ReasonError):
        case_reasons.parse_reason(
            {"reason_key": "spam", "rule_slug": "internal"}, case_reasons.CLOSE_KEYS, db, allow_rules=False)


def test_edit_conflict_keeps_submitted_version(app, db, admin_client):
    rules.create_rule(db, "race", "T", "a", "n", "u")
    rules.update_rule(db, "race", "T", "b", "n2", "other", 1)
    url = "/admin/moderaattoriohjeet/race/muokkaa"
    admin_client.get(url)
    with admin_client.session_transaction() as sess:
        token = sess["governance_csrf_token"]
    data = {"title": "T", "body": "stale", "note": "m", "version": "1", "csrf_token": token}
    resp = admin_client.post(url, data=data)
    assert resp.status_code == 400
    assert 'name="version" value="1"' in resp.get_data(as_text=True)
    assert rules.get_rule(db, "race")["version"] == 2
