"""Analytics live in one hub; the old pages redirect there."""

import re


def test_old_most_viewed_list_redirects_to_the_hub(admin_client):
    response = admin_client.get("/admin/demo_analytics?page=2")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/stats?include_past=1")


def test_old_per_demo_page_redirects_to_the_one_demo_page(admin_client, seeded_data):
    demo_id = seeded_data["demo_id"]
    response = admin_client.get(f"/admin/per_demo_analytics/{demo_id}")
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/admin/analytics/demonstration/{demo_id}")
    assert admin_client.get("/admin/per_demo_analytics/not-an-id").status_code == 404


def test_hub_tabs_on_every_analytics_page(admin_client, seeded_data):
    demo_id = seeded_data["demo_id"]
    for url, current in (
        ("/admin/stats", "Mielenosoitusten katselut"),
        ("/admin/analytics/", "Koko palvelu"),
        ("/admin/analytics/overall_24h", "Viimeiset 24 h"),
    ):
        page = admin_client.get(url).get_data(as_text=True)
        nav = re.search(r"data-analytics-tabs>(.*?)</nav>", page, re.S)
        assert nav, url
        assert re.findall(r'aria-current="page"><i[^>]*></i>([^<]+)</a>', nav.group(1)) == [current], url

    stats = admin_client.get("/admin/stats?include_past=1").get_data(as_text=True)
    assert "/admin/per_demo_analytics/" not in stats
    command_center = admin_client.get(f"/admin/demo/command-center/{demo_id}").get_data(as_text=True)
    assert f"/admin/analytics/demonstration/{demo_id}" in command_center
    demo_page = admin_client.get(f"/admin/analytics/demonstration/{demo_id}").get_data(as_text=True)
    assert "Perinteinen katseluanalytiikka" not in demo_page
    assert f'/admin/demo/command-center/{demo_id}' in demo_page


def test_sidebar_has_one_analytics_entry(admin_client):
    page = admin_client.get("/admin/stats").get_data(as_text=True)
    links = re.findall(r'class="nav-link admin-sidebar-link[^"]*" href="([^"]+)"', page)
    assert "/admin/stats" in links
    assert "/admin/analytics/" not in links


def test_site_traffic_precedes_reports_and_follows_range(admin_client):
    page = admin_client.get("/admin/analytics/?range=7").get_data(as_text=True)
    assert re.search(r'data-range="7"[^>]+aria-pressed="true"', page)
    daily = page.split('id="daily"', 1)[1].split("</details>", 1)[0]
    assert daily.count('<th scope="row">') == 7
    assert page.index('id="daily"') < page.index('id="site-top-pages-title"') < page.index('id="performance"')
    assert not re.search(r'id="performance"[^>]*open', page)

    filtered = admin_client.get("/admin/analytics/?range=7&vitals_metric=CLS").get_data(as_text=True)
    assert re.search(r'id="performance"[^>]*open', filtered)
    assert 'name="vitals_metric" value="CLS"' in filtered


def test_empty_site_traffic_distinguishes_unavailable_visitors(admin_client, db):
    db.site_analytics.delete_many({})
    db.site_analytics_visitors.delete_many({})
    page = admin_client.get("/admin/analytics/").get_data(as_text=True)
    summary = page.split('id="site-traffic-title"', 1)[1].split('id="daily"', 1)[0]
    assert "<strong>0</strong>" in summary
    assert "admin-site-analytics__metric-unavailable" in summary
    assert 'id="siteTrafficChart"' not in summary
