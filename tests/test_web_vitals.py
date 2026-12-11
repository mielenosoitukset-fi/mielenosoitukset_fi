"""Privacy, aggregation, and delivery contracts for first-party Web Vitals."""

from importlib import import_module
from inspect import unwrap
from pathlib import Path
from unittest.mock import Mock

import pytest

from mielenosoitukset_fi.utils import site_analytics


ROOT = Path(__file__).parents[1]


def _collection(db):
    return db[site_analytics.WEB_VITALS_COLLECTION]


def _headers(path="/demonstration/example"):
    return {
        "Referer": f"http://localhost{path}",
        "User-Agent": "Mozilla/5.0 (Linux; Android 13; Mobile) Chrome/124",
    }


def test_vitals_endpoint_stores_only_coarse_aggregate_dimensions(
    client, db, seeded_data
):
    response = client.post(
        "/api/analytics/vitals",
        json={"metric": "LCP", "value": 1632.4, "id": "must-not-be-stored"},
        headers=_headers("/demonstration/secret-resource-id"),
    )

    assert response.status_code == 200
    document = _collection(db).find_one()
    assert document["metric"] == "LCP"
    assert document["page_type"] == "demonstration"
    assert document["device"] == "mobile"
    assert document["count"] == 1
    assert document["sum"] == 1632.4
    assert sum(document["histogram"].values()) == 1
    for forbidden in ("id", "resource_id", "url", "path", "visitor", "session"):
        assert forbidden not in document


def test_vitals_endpoint_rejects_cross_origin_invalid_and_bot_input(
    client, db, seeded_data
):
    collection = _collection(db)

    client.post(
        "/api/analytics/vitals",
        json={"metric": "LCP", "value": 1200},
        headers={**_headers(), "Referer": "https://evil.example/demo"},
    )
    client.post(
        "/api/analytics/vitals",
        json={"metric": "LCP", "value": 1200},
        headers={**_headers(), "User-Agent": "Googlebot/2.1"},
    )
    for payload in (
        {"metric": "unknown", "value": 1},
        {"metric": "CLS", "value": -1},
        {"metric": "INP", "value": "not-a-number"},
        {"metric": "INP", "value": float("nan")},
    ):
        client.post("/api/analytics/vitals", json=payload, headers=_headers())

    assert collection.count_documents({}) == 0


def test_vitals_endpoint_rejects_oversized_bodies_before_parsing(
    client, db, seeded_data
):
    collection = _collection(db)

    response = client.post(
        "/api/analytics/vitals",
        data=b"x" * 513,
        content_type="application/octet-stream",
        headers=_headers(),
    )

    assert response.status_code == 200
    assert collection.count_documents({}) == 0


def test_vitals_endpoint_accepts_bounded_chunked_body_without_content_length(
    client, db, seeded_data
):
    response = client.open(
        "/api/analytics/vitals",
        method="POST",
        data=b'{"metric":"TTFB","value":321}',
        content_type="application/json",
        headers=_headers(),
        environ_overrides={"CONTENT_LENGTH": "", "wsgi.input_terminated": True},
    )

    assert response.status_code == 200
    assert _collection(db).count_documents({"metric": "TTFB"}) == 1


def test_vitals_endpoint_bounds_chunked_body_without_content_length(
    client, db, seeded_data
):
    response = client.open(
        "/api/analytics/vitals",
        method="POST",
        data=b"x" * 513,
        content_type="application/octet-stream",
        headers=_headers(),
        environ_overrides={"CONTENT_LENGTH": "", "wsgi.input_terminated": True},
    )

    assert response.status_code == 200
    assert _collection(db).count_documents({}) == 0


def test_vitals_summary_reports_bounded_histogram_percentiles(
    client, db, seeded_data
):
    for value in range(1000, 2000, 100):
        client.post(
            "/api/analytics/vitals",
            json={"metric": "LCP", "value": value},
            headers=_headers("/demonstrations"),
        )

    summary = {
        row["metric"]: row
        for row in site_analytics.get_web_vitals_summary(days=7)
    }
    assert summary["LCP"] == {
        "metric": "LCP",
        "count": 10,
        "excluded": 0,
        "sufficient": True,
        "average": 1450.0,
        "p50": 1400,
        "p75": 1700,
        "p95": 1900,
        "p99": 1900,
        "p50_overflow": False,
        "p75_overflow": False,
        "p95_overflow": False,
        "p99_overflow": False,
    }
    assert summary["INP"]["count"] == 0
    assert summary["INP"]["p50"] is None


def test_summary_and_explorer_flag_percentiles_above_the_top_bucket(
    client, db, seeded_data
):
    for value in [1000] * 8 + [70000] * 4:
        client.post(
            "/api/analytics/vitals",
            json={"metric": "TTFB", "value": value},
            headers=_headers("/demonstrations"),
        )

    summary = {
        row["metric"]: row for row in site_analytics.get_web_vitals_summary(days=7)
    }["TTFB"]
    assert summary["p50"] == 1000 and summary["p50_overflow"] is False
    assert summary["p95"] == 60000 and summary["p95_overflow"] is True
    explorer = site_analytics.get_web_vitals_explorer(days=7, metric="TTFB")
    site = explorer["rows"][0]
    assert site["p99"] == 60000 and site["p99_overflow"] is True


def test_web_vitals_migration_is_registered_and_bounded(db, seeded_data):
    from mielenosoitukset_fi.utils import migration_runner
    from mielenosoitukset_fi.utils.migrations import migration_010_web_vitals

    assert "010_web_vitals" in [item["id"] for item in migration_runner.MIGRATIONS]
    migration_010_web_vitals.migrate_web_vitals(db)
    indexes = list(_collection(db).list_indexes())
    assert any(index.get("unique") for index in indexes)
    assert any(index.get("expireAfterSeconds") == 0 for index in indexes)


def test_public_pages_load_pinned_first_party_vitals_without_identifiers():
    base = (ROOT / "mielenosoitukset_fi/templates/base.html").read_text()
    script = (ROOT / "mielenosoitukset_fi/static/js/site_analytics.js").read_text()

    assert (
        "https://cdn2.mielenosoitukset.fi/vendor/web-vitals/6.2.2/"
        "web-vitals.iife.js"
    ) in base
    assert (
        'integrity="sha256-Hl6bmva41xz+9QjlqGnFO0zyu8ytjJtaxmTDTpP2FRo="'
        in base
    )
    for private_prefix in ("/admin", "/users", "/board", "/developer"):
        assert f"not request.path.startswith('{private_prefix}')" in base
        assert f'path.indexOf("{private_prefix}") === 0' in script
    assert 'window.webVitals.onLCP(sendVital, { reportAllChanges: true })' in script
    assert 'window.webVitals.onINP(sendVital, { reportAllChanges: true })' in script
    assert 'window.webVitals.onCLS(sendVital, { reportAllChanges: true })' in script
    assert "window.webVitals.onTTFB(sendVital)" in script
    assert 'window.addEventListener("pagehide", flushVitals)' in script
    assert 'document.addEventListener("visibilitychange"' in script
    assert 'document.visibilityState === "hidden"' in script
    assert 'window.addEventListener("pageshow"' in script
    assert "if (!event.persisted) return;" in script
    assert "visit = newVisit();" in script
    # The per-visit nonce lives only in memory and comes from the crypto API.
    assert "window.crypto.getRandomValues(bytes)" in script
    for storage in ("localStorage", "sessionStorage", "document.cookie", "indexedDB"):
        assert storage not in script
    # Only the allowlisted metric fields are read: no metric id, entries,
    # URLs, elements or selectors from the web-vitals attribution build.
    assert "metric.id" not in script
    assert "metric.entries" not in script
    for attribution_field in (
        "lcpEntry", "lcpResourceEntry", "url", "target", "largestShiftTarget",
        "interactionTarget", "navigationEntry", "longAnimationFrameEntries",
        "element", "selector",
    ):
        assert f"attribution.{attribution_field}" not in script
        assert f'"{attribution_field}"' not in script
    assert "var attribution = metric.attribution;" in script
    assert 'waiting: "waitingDuration"' in script
    assert 'request: "requestDuration"' in script


def _install_vitals_harness(browser_page, crypto=True):
    browser_page.evaluate(
        """crypto => {
            window.vitalCallbacks = {};
            window.vitalBeacons = [];
            window.webVitals = {};
            for (const name of ["CLS", "INP", "LCP", "TTFB"]) {
                window.webVitals[`on${name}`] = callback => {
                    window.vitalCallbacks[name] = callback;
                };
            }
            navigator.sendBeacon = (url, body) => {
                window.vitalBeacons.push({ url, body });
                return true;
            };
            if (!crypto) Object.defineProperty(window, "crypto", { value: undefined });
        }""",
        crypto,
    )
    browser_page.add_script_tag(
        path=str(ROOT / "mielenosoitukset_fi/static/js/site_analytics.js")
    )


def _beacons(browser_page):
    return browser_page.evaluate(
        """() => Promise.all(window.vitalBeacons.map(async ({ url, body }) => ({
            url, payload: JSON.parse(await body.text())
        })))"""
    )


def _hide(browser_page):
    browser_page.evaluate(
        """() => {
            Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
            document.dispatchEvent(new Event("visibilitychange"));
        }"""
    )


@pytest.mark.e2e
@pytest.mark.parametrize("persisted", [False, True])
def test_pagehide_flushes_vitals_once_and_restoration_starts_a_new_visit(
    browser_page, persisted
):
    _install_vitals_harness(browser_page)

    # Exercise pagehide without visibilitychange, as a fallback for cache entry.
    browser_page.evaluate(
        """persisted => {
            window.vitalCallbacks.LCP({ name: "LCP", value: 1200, navigationType: "navigate" });
            window.vitalCallbacks.LCP({ name: "LCP", value: 1600, navigationType: "navigate" });
            window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted }));
        }""",
        persisted,
    )
    first = _beacons(browser_page)
    assert [beacon["url"] for beacon in first] == ["/api/analytics/vitals"]
    payload = first[0]["payload"]
    nonce = payload.pop("nonce")
    assert len(nonce) == 32 and int(nonce, 16) >= 0
    assert payload == {"metric": "LCP", "value": 1600, "nav": "navigate", "ect": payload["ect"], "seq": 1}
    assert payload["ect"] in {"", "slow-2g", "2g", "3g", "4g"}

    # An unchanged value is not sent again by a later hide or pagehide.
    _hide(browser_page)
    browser_page.evaluate(
        """() => window.dispatchEvent(new PageTransitionEvent("pagehide"))"""
    )
    assert len(_beacons(browser_page)) == 1

    # A restored bfcache page is a new visit with a new nonce and sequence.
    browser_page.evaluate(
        """() => {
            window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
            window.vitalCallbacks.LCP({ name: "LCP", value: 900, navigationType: "back-forward-cache" });
            window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
        }"""
    )
    restored = _beacons(browser_page)[1]["payload"]
    assert restored["nonce"] != nonce
    assert restored["seq"] == 1
    assert restored["nav"] == "back-forward-cache"
    assert restored["value"] == 900


@pytest.mark.e2e
def test_later_cls_growth_is_sent_as_a_replacement_with_the_same_nonce(browser_page):
    _install_vitals_harness(browser_page)

    browser_page.evaluate(
        """() => {
            window.vitalCallbacks.CLS({ name: "CLS", value: 0.05, navigationType: "reload" });
            window.vitalCallbacks.TTFB({
                name: "TTFB", value: 420, navigationType: "reload",
                attribution: {
                    waitingDuration: 3.04, cacheDuration: 0, dnsDuration: 12.26,
                    connectionDuration: 40, requestDuration: 364.7,
                    navigationEntry: { name: "https://example.invalid/private?q=1" },
                },
            });
        }"""
    )
    _hide(browser_page)
    browser_page.evaluate(
        """() => window.vitalCallbacks.CLS({ name: "CLS", value: 0.31, navigationType: "reload" })"""
    )
    _hide(browser_page)

    beacons = [beacon["payload"] for beacon in _beacons(browser_page)]
    assert [(b["metric"], b["seq"]) for b in beacons] == [("CLS", 1), ("TTFB", 1), ("CLS", 2)]
    assert beacons[0]["nonce"] == beacons[2]["nonce"] == beacons[1]["nonce"]
    assert beacons[2]["value"] == 0.31
    assert beacons[1]["parts"] == {
        "waiting": 3, "cache": 0, "dns": 12.3, "connection": 40, "request": 364.7,
    }
    assert "example.invalid" not in str(beacons)


@pytest.mark.e2e
def test_without_crypto_each_metric_is_sent_once(browser_page):
    _install_vitals_harness(browser_page, crypto=False)

    browser_page.evaluate(
        """() => window.vitalCallbacks.CLS({ name: "CLS", value: 0.05 })"""
    )
    _hide(browser_page)
    browser_page.evaluate(
        """() => window.vitalCallbacks.CLS({ name: "CLS", value: 0.4 })"""
    )
    _hide(browser_page)

    beacons = [beacon["payload"] for beacon in _beacons(browser_page)]
    assert beacons == [{"metric": "CLS", "value": 0.05, "nav": "", "ect": beacons[0]["ect"]}]


@pytest.mark.parametrize("summary_fails", [False, True])
def test_admin_overview_reads_vitals_once_and_preserves_devices(
    app, monkeypatch, summary_fails
):
    analytics = import_module("mielenosoitukset_fi.admin.admin_site_analytics_bp")

    for name in (
        "get_overview", "get_traffic_series", "get_visitor_overview",
        "get_visitor_series", "get_top_pages", "get_event_totals",
        "get_top_event_resources",
    ):
        monkeypatch.setattr(analytics, name, Mock(return_value=[]))
    devices = [{"value": "mobile", "count": 12}]
    breakdown = Mock(
        side_effect=lambda dimension, **kwargs: devices if dimension == "device" else []
    )
    monkeypatch.setattr(analytics, "get_breakdown", breakdown)
    summary = {"metric": "TTFB", "rows": [], "series": {}, "labels": []}
    read_vitals = Mock(
        return_value=summary,
        side_effect=RuntimeError("optional storage unavailable") if summary_fails else None,
    )
    monkeypatch.setattr(analytics, "get_web_vitals_explorer", read_vitals)
    monkeypatch.setattr(analytics, "log_admin_action_V2", Mock())
    render = Mock(return_value="dashboard rendered")
    monkeypatch.setattr(analytics, "render_template", render)

    with app.test_request_context("/admin/analytics/?range=7"):
        assert unwrap(analytics.site_overview)() == "dashboard rendered"

    read_vitals.assert_called_once_with(days=7, metric="TTFB")
    assert render.call_args.kwargs["devices"] == devices
    assert render.call_args.kwargs["vitals_explorer"] == (None if summary_fails else summary)
    assert render.call_args.kwargs["range_days"] == 7
    assert breakdown.call_args_list[1].args == ("device",)


@pytest.mark.e2e
def test_map_and_external_link_events_are_still_sent(browser_page):
    browser_page.evaluate(
        """() => {
            const map = document.createElement("div");
            map.className = "leaflet-container";
            document.body.appendChild(map);
            const link = document.createElement("a");
            link.href = "https://www.facebook.com/some/private/path?x=1";
            link.textContent = "Facebook";
            link.addEventListener("click", event => event.preventDefault());
            document.body.appendChild(link);
        }"""
    )
    _install_vitals_harness(browser_page)
    errors = []
    browser_page.on("pageerror", lambda error: errors.append(str(error)))
    browser_page.evaluate(
        """() => {
            document.querySelector(".leaflet-container").dispatchEvent(new PointerEvent("pointerdown"));
            document.querySelector("a").click();
        }"""
    )
    beacons = _beacons(browser_page)
    assert errors == []
    assert [beacon["url"] for beacon in beacons] == ["/api/analytics/event", "/api/analytics/event"]
    assert [beacon["payload"]["event"] for beacon in beacons] == ["map_interaction", "external_link"]
    assert beacons[1]["payload"]["resource_id"] == "www.facebook.com"
