"""The dashboard summarizes active tasks without taking any action in Hallinto."""

from tests.conftest import _client_for_user
from tests.test_city_scoped_admin import _create_scoped_admin

HALLINTO = "https://hallinto.example.test"


def test_personal_tasks_only_for_full_admins(app, db, admin_client, user_client, monkeypatch):
    monkeypatch.setitem(app.config, "HALLINTO_URL", None)
    assert 'id="hallinto-tasks"' not in admin_client.get("/admin/dashboard").text
    monkeypatch.setitem(app.config, "HALLINTO_URL", HALLINTO + "/")
    city = _client_for_user(app, _create_scoped_admin(db, ["turku"], ["EDIT_CASE", "LIST_CASES", "VIEW_CASE"]))
    for client in (city, user_client):
        assert "admin_hallinto_tasks.js" not in client.get("/admin/dashboard").text
    html = admin_client.get("/admin/dashboard").text
    assert html.index('id="hallinto-tasks"') < html.index('id="moderation"')
    assert f'href="{HALLINTO}/notifications"' in html


def test_task_groups_and_fallbacks(app, seeded_data, live_server, browser_page, monkeypatch):
    monkeypatch.setitem(app.config, "HALLINTO_URL", HALLINTO)
    account = str(seeded_data["admin_id"])
    cookie = app.session_interface.get_signing_serializer(app).dumps({"_user_id": account, "_fresh": True})
    browser_page.context.add_cookies([{"name": app.config["SESSION_COOKIE_NAME"], "value": cookie, "url": live_server}])
    tasks = [
        {"action": "Valmistele asia ja tarvittavat selvitykset", "urgent": False, "shared": False},
        {"action": "Tarkista päätösehdotus ja kirjaa ratkaisu", "urgent": True, "shared": False},
        {"action": "Ylläpitotilin tarkistus", "urgent": True, "shared": True, "due": "2027-02-01"},
    ]
    responses = [(200, tasks, False), (200, [], False), (200, [], True), (401, [], False), (503, [], False)]
    accounts = []

    def summary(route):
        accounts.append(route.request.headers.get("x-dashboard-account"))
        code, items, partial = responses.pop(0)
        route.fulfill(status=code, json={"tasks": items, "incomplete": partial},
                      headers={"Access-Control-Allow-Origin": live_server, "Access-Control-Allow-Credentials": "true"})

    browser_page.route(HALLINTO + "/api/dashboard-tasks", summary)
    panel = browser_page.locator("#hallinto-tasks")
    for expected in ("1.2.2027", "Ei avoimia", "Osa tehtävistä", "Kirjaudu Hallintoon", "Tehtäviä ei voitu"):
        browser_page.goto(live_server + "/admin/dashboard", wait_until="domcontentloaded")
        panel.get_by_text(expected, exact=False).first.wait_for()
        assert browser_page.locator("#moderation").is_visible()
        if expected == "1.2.2027":
            assert panel.locator("ul").first.locator("li").first.inner_text().endswith(tasks[1]["action"])
            assert panel.locator("ul").last.locator("li").count() == 1
    assert accounts == [account] * 5
