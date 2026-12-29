import pytest


@pytest.mark.parametrize("language", ["fi", "en", "sv"])
def test_admin_language_is_separate_and_keeps_filters(admin_client, language):
    with admin_client.session_transaction() as session:
        session["locale"] = "fi"
    target = "/admin/kampanja/ilmoittautumiset?lahde=pride"
    response = admin_client.post("/admin/language", data={"language": language, "next": target})
    assert response.status_code == 303 and response.location == target
    for url in (target, "/admin/dashboard"):
        html = admin_client.get(url).get_data(as_text=True)
        assert f'<html lang="{language}"' in html
        assert f'name="language" value="{language}"' in html
        assert 'href="/admin/kampanja/ilmoittautumiset"' in html
    with admin_client.session_transaction() as session:
        assert session["locale"] == "fi"


def test_language_options_and_redirect_are_restricted(app, user_client, monkeypatch):
    monkeypatch.setitem(app.config, "BABEL_SUPPORTED_LOCALES", ["fi"])
    html = user_client.get("/admin/dashboard").get_data(as_text=True)
    assert 'id="admin-language"' not in html
    assert 'href="/admin/kampanja/ilmoittautumiset"' not in html
    assert user_client.post("/admin/language", data={"language": "sv"}).status_code == 400
    response = user_client.post("/admin/language", data={"language": "fi", "next": "//example.org"})
    assert response.location == "/admin/dashboard"
