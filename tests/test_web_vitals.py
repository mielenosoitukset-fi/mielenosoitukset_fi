"""Privacy, aggregation, and delivery contracts for first-party Web Vitals."""

from importlib import import_module
from inspect import unwrap
from pathlib import Path
from unittest.mock import Mock
import re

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
    # A capture listener, so the new visit exists before web-vitals reports a
    # restored page's TTFB from its own capture-phase listener.
    assert "if (event.persisted) visit = newVisit();\n  }, true);" in script
    assert "visit = newVisit();" in script
    # The per-visit nonce lives only in memory and comes from the crypto API.
    assert "window.crypto.getRandomValues(bytes)" in script
    for storage in ("localStorage", "sessionStorage", "document.cookie", "indexedDB"):
        assert storage not in script
    # Only the allowlisted metric fields are read: no metric id, elements or
    # selectors, and nothing from the attribution build. From TTFB's
    # navigation entry only the timing fields the sub-parts need are read
    # (never its name, which is the URL). For LCP the element's URL is read to
    # find its resource entry and name its host class, and only timings and
    # sizes are read from that entry; the URL itself is never sent.
    assert "metric.id" not in script
    assert "metric.attribution" not in script
    assert script.count("metric.entries") == 5
    assert "var navEntry = metric.entries && metric.entries[0];" in script
    assert set(re.findall(r"\bnavEntry\.(\w+)", script)) == {
        "entryType", "activationStart", "workerStart", "fetchStart",
        "domainLookupStart", "connectStart", "connectEnd",
    }
    assert set(re.findall(r"\blcpEntry\.(\w+)", script)) == {"url"}
    assert set(re.findall(r"\blcpNav\.(\w+)", script)) == {"activationStart", "responseStart"}
    assert set(re.findall(r"\bresource\.(\w+)", script)) == {
        "requestStart", "startTime", "responseEnd", "transferSize", "encodedBodySize",
        "decodedBodySize",
    }
    assert set(re.findall(r"\bresources\[i\]\.(\w+)", script)) == {"name"}
    # Beacon fields are written in one place each; lh and lc are classes.
    assert set(re.findall(r"\bpayload\.(\w+) =", script)) == {
        "nonce", "seq", "parts", "lh", "lc", "auto"}
    # ...and through no other route the pin above would miss.
    assert "Object.assign(payload" not in script
    assert "payload[" not in script
    for attribution_field in (
        "lcpEntry", "lcpResourceEntry", "url", "target", "largestShiftTarget",
        "interactionTarget", "navigationEntry", "longAnimationFrameEntries",
        "element", "selector",
    ):
        assert f"attribution.{attribution_field}" not in script
        assert f'"{attribution_field}"' not in script


# An ordinary Linux desktop Chrome, with the exact user agent the December 2026
# crawler used: the harness emulates it so Playwright's own automation flag does
# not reach the beacons, and so a plain user agent is shown never to be flagged.
HUMAN_BROWSER = {
    "webdriver": False,
    "ua": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/145.0.0.0 Safari/537.36",
    "hints": {"brands": [{"brand": "Chromium", "version": "145"},
                         {"brand": "Google Chrome", "version": "145"}],
              "platform": "Linux"},
}


def _install_vitals_harness(browser_page, crypto=True, browser=HUMAN_BROWSER):
    browser_page.evaluate(
        """browser => {
            const define = (name, value) => Object.defineProperty(
                Navigator.prototype, name, { get: () => value, configurable: true });
            define("webdriver", browser.webdriver);
            define("userAgent", browser.ua);
            define("userAgentData", browser.hints);
            // Tests run on about:blank, which is not a secure context; a real
            // page on the site is (HTTPS).
            Object.defineProperty(window, "isSecureContext", {
                get: () => browser.secure !== false, configurable: true });
        }""",
        browser,
    )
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
                entries: [{
                    entryType: "navigation", name: "https://example.invalid/private?q=1",
                    activationStart: 0, workerStart: 0, fetchStart: 3.04,
                    domainLookupStart: 3.04, connectStart: 15.3, connectEnd: 55.3,
                    responseStart: 420,
                }],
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
@pytest.mark.parametrize("browser,expected", [
    (HUMAN_BROWSER, None),
    ({**HUMAN_BROWSER, "webdriver": True}, "wd"),
    ({**HUMAN_BROWSER, "hints": {"brands": [{"brand": "HeadlessChrome", "version": "145"}],
                                 "platform": "Linux"}}, "hb"),
    ({**HUMAN_BROWSER, "hints": None}, "nd"),
    ({**HUMAN_BROWSER, "ua": HUMAN_BROWSER["ua"].replace("X11; Linux x86_64", "Windows NT 10.0; Win64; x64")},
     "pm"),
    ({**HUMAN_BROWSER, "webdriver": True, "hints": None}, "wd,nd"),
    # Client hints present but without brands (a crawler that blanks them).
    ({**HUMAN_BROWSER, "hints": {"brands": [], "platform": ""}}, "nd"),
    # ChromeOS Flex and Chromium builds report "Chromium OS" for a CrOS agent.
    ({**HUMAN_BROWSER, "ua": HUMAN_BROWSER["ua"].replace("X11; Linux x86_64", "X11; CrOS x86_64 14541.0.0"),
      "hints": {**HUMAN_BROWSER["hints"], "platform": "Chromium OS"}}, None),
    # Client hints exist only in secure contexts, so their absence there is no signal.
    ({**HUMAN_BROWSER, "hints": None, "secure": False}, None),
])
def test_automation_signals_are_sent_as_short_codes_only(browser_page, browser, expected):
    _install_vitals_harness(browser_page, browser=browser)
    browser_page.evaluate(
        """() => window.vitalCallbacks.TTFB({ name: "TTFB", value: 300, navigationType: "navigate" })"""
    )
    _hide(browser_page)
    payload = _beacons(browser_page)[0]["payload"]
    assert payload.get("auto") == expected
    assert "Chrome/145" not in str(payload) and "Linux" not in str(payload)


# Fixture navigation entries and the parts the web-vitals 6.2.2 attribution
# build's onTTFB formulas give for them (src/attribution/onTTFB.ts), worked out
# by hand. The library's TTFB value is max(responseStart - activationStart, 0).
_TTFB_FIXTURES = {
    "navigate": (
        {"fetchStart": 2.5, "workerStart": 0, "domainLookupStart": 5,
         "connectStart": 17.3, "connectEnd": 57.3, "responseStart": 420},
        420,
        {"waiting": 2.5, "cache": 2.5, "dns": 12.3, "connection": 40, "request": 362.7},
    ),
    "service worker: waiting ends at workerStart": (
        {"fetchStart": 4, "workerStart": 1.2, "domainLookupStart": 30,
         "connectStart": 30, "connectEnd": 30, "responseStart": 95},
        95,
        {"waiting": 1.2, "cache": 28.8, "dns": 0, "connection": 0, "request": 65},
    ),
    "prerender activated during the connection": (
        {"activationStart": 100, "fetchStart": 3, "domainLookupStart": 6,
         "connectStart": 10, "connectEnd": 130, "responseStart": 300},
        200,
        {"waiting": 0, "cache": 0, "dns": 0, "connection": 30, "request": 170},
    ),
    "prerender activated after the response": (
        {"activationStart": 1000, "fetchStart": 3, "domainLookupStart": 6,
         "connectStart": 10, "connectEnd": 30, "responseStart": 200},
        0,
        {"waiting": 0, "cache": 0, "dns": 0, "connection": 0, "request": 0},
    ),
    "inconsistent timings are clamped at zero": (
        {"fetchStart": 2, "workerStart": 8, "domainLookupStart": 5,
         "connectStart": 9, "connectEnd": 60, "responseStart": 50},
        50,
        {"waiting": 8, "cache": 0, "dns": 4, "connection": 51, "request": 0},
    ),
}


@pytest.mark.e2e
@pytest.mark.parametrize("case", list(_TTFB_FIXTURES))
def test_ttfb_parts_follow_the_web_vitals_attribution_formulas(browser_page, case):
    entry, value, expected = _TTFB_FIXTURES[case]
    _install_vitals_harness(browser_page)
    browser_page.evaluate(
        """([entry, value]) => window.vitalCallbacks.TTFB({
            name: "TTFB", value, navigationType: entry.activationStart ? "prerender" : "navigate",
            entries: [{ entryType: "navigation", name: "https://example.invalid/x", ...entry }],
        })""",
        [entry, value],
    )
    _hide(browser_page)
    (beacon,) = [b["payload"] for b in _beacons(browser_page)]
    assert beacon["value"] == value
    assert beacon["parts"] == expected
    assert "example.invalid" not in str(beacon)


@pytest.mark.e2e
@pytest.mark.parametrize("metric", [
    {"name": "TTFB", "value": 0, "navigationType": "back-forward-cache", "entries": []},
    {"name": "TTFB", "value": 0, "navigationType": "back-forward-cache",
     "entries": [{"entryType": "navigation", "fetchStart": 1, "responseStart": 9}]},
    {"name": "TTFB", "value": 300, "navigationType": "navigate", "entries": []},
    {"name": "TTFB", "value": 300, "navigationType": "navigate",
     "entries": [{"entryType": "soft-navigation", "responseStart": 9}]},
])
def test_ttfb_without_a_navigation_entry_sends_no_parts(browser_page, metric):
    _install_vitals_harness(browser_page)
    browser_page.evaluate("metric => window.vitalCallbacks.TTFB(metric)", metric)
    _hide(browser_page)
    (beacon,) = [b["payload"] for b in _beacons(browser_page)]
    assert "parts" not in beacon


@pytest.mark.e2e
def test_bfcache_restore_ttfb_belongs_to_the_new_visit(browser_page):
    """web-vitals reports a restored page's TTFB from a capture-phase pageshow
    listener added after load; the new visit must already exist by then."""
    _install_vitals_harness(browser_page)
    browser_page.evaluate(
        """() => {
            window.vitalCallbacks.TTFB({ name: "TTFB", value: 300, navigationType: "navigate", entries: [] });
            window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
            // Like web-vitals' onBFCacheRestore: capture phase, registered later.
            window.addEventListener("pageshow", event => {
                if (event.persisted) window.vitalCallbacks.TTFB({
                    name: "TTFB", value: 0, navigationType: "back-forward-cache", entries: [],
                });
            }, true);
            window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
        }"""
    )
    _hide(browser_page)
    first, restored = [b["payload"] for b in _beacons(browser_page)]
    assert first["value"] == 300 and first["seq"] == 1
    assert restored["nonce"] != first["nonce"]
    assert (restored["metric"], restored["value"], restored["nav"], restored["seq"]) == (
        "TTFB", 0, "back-forward-cache", 1)
    assert "parts" not in restored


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


_LCP_NAV = {"activationStart": 0, "responseStart": 400}
_CDN_IMAGE = "https://cdn2.mielenosoitukset.fi/uploads/private-name.jpg?v=1"
_OTHER_IMAGE = "https://images.example.invalid/private-name.jpg"
_CDN_VIDEO = "https://cdn2.mielenosoitukset.fi/uploads/private-name.mp4"

# LCP entry, resource entry, navigation entry, value, and the parts and
# classes the web-vitals 6.2.2 attribution formulas (src/attribution/onLCP.ts)
# give for them, worked out by hand.
_LCP_FIXTURES = {
    "image from cdn2 over the network": (
        {"url": _CDN_IMAGE},
        {"name": _CDN_IMAGE, "requestStart": 900, "startTime": 850, "responseEnd": 1500,
         "transferSize": 30000, "encodedBodySize": 29700, "decodedBodySize": 29700},
        _LCP_NAV, 2000,
        {"ttfb": 400, "load_delay": 500, "load_duration": 600, "render_delay": 500},
        "cdn2", "network",
    ),
    "cross-origin image without Timing-Allow-Origin": (
        {"url": _OTHER_IMAGE},
        {"name": _OTHER_IMAGE, "requestStart": 0, "startTime": 850, "responseEnd": 1500,
         "transferSize": 0, "encodedBodySize": 0, "decodedBodySize": 0},
        _LCP_NAV, 2000,
        {"ttfb": 400, "load_delay": 450, "load_duration": 650, "render_delay": 500},
        "other", "opaque",
    ),
    "text element": (
        {"url": ""}, None, _LCP_NAV, 1200,
        {"ttfb": 400, "load_delay": 0, "load_duration": 0, "render_delay": 800},
        "text", "none",
    ),
    "cached image on a prerendered page": (
        {"url": _CDN_IMAGE},
        {"name": _CDN_IMAGE, "requestStart": 0, "startTime": 500, "responseEnd": 520,
         "transferSize": 0, "encodedBodySize": 5000, "decodedBodySize": 5000},
        {"activationStart": 300, "responseStart": 200}, 900,
        {"ttfb": 0, "load_delay": 200, "load_duration": 20, "render_delay": 680},
        "cdn2", "hit",
    ),
    "revalidated image": (
        {"url": _CDN_IMAGE},
        {"name": _CDN_IMAGE, "requestStart": 900, "startTime": 850, "responseEnd": 1000,
         "transferSize": 300, "encodedBodySize": 29700, "decodedBodySize": 29700},
        _LCP_NAV, 1100,
        {"ttfb": 400, "load_delay": 500, "load_duration": 100, "render_delay": 100},
        "cdn2", "revalidated",
    ),
    "image without a resource timing entry": (
        {"url": _CDN_IMAGE}, None, _LCP_NAV, 1000,
        {"ttfb": 400, "load_delay": 0, "load_duration": 0, "render_delay": 600},
        "cdn2", "missing",
    ),
    "inline data image": (
        {"url": "data:image/png;base64,AAAA"}, None, _LCP_NAV, 700,
        {"ttfb": 400, "load_delay": 0, "load_duration": 0, "render_delay": 300},
        "inline", "none",
    ),
    # A video's first frame paints before the file has finished loading, so
    # the load duration ends at the LCP value and nothing is left to render.
    "video still loading at LCP": (
        {"url": _CDN_VIDEO},
        {"name": _CDN_VIDEO, "requestStart": 900, "startTime": 850, "responseEnd": 5000,
         "transferSize": 900000, "encodedBodySize": 899700, "decodedBodySize": 899700},
        _LCP_NAV, 2000,
        {"ttfb": 400, "load_delay": 500, "load_duration": 1100, "render_delay": 0},
        "cdn2", "network",
    ),
}


def _stub_performance(browser_page, navigation, resources, now=60000):
    # A fixed clock: the page checks responseStart < performance.now().
    browser_page.evaluate(
        """([navigation, resources, now]) => {
            performance.getEntriesByType = type =>
                type === "navigation" ? (navigation ? [navigation] : [])
                : type === "resource" ? resources : [];
            performance.now = () => now;
        }""",
        [navigation, resources, now],
    )


@pytest.mark.e2e
@pytest.mark.parametrize("case", list(_LCP_FIXTURES))
def test_lcp_parts_follow_the_web_vitals_attribution_formulas(browser_page, case):
    lcp_entry, resource, navigation, value, parts, host, cache = _LCP_FIXTURES[case]
    _install_vitals_harness(browser_page)
    unrelated = {"name": "https://cdn2.mielenosoitukset.fi/other.jpg", "requestStart": 1,
                 "startTime": 1, "responseEnd": 2, "transferSize": 1, "encodedBodySize": 1,
                 "decodedBodySize": 1}
    _stub_performance(browser_page, navigation, [unrelated] + ([resource] if resource else []))
    browser_page.evaluate(
        """([entry, value]) => window.vitalCallbacks.LCP({
            name: "LCP", value, navigationType: "navigate",
            entries: [{ entryType: "largest-contentful-paint", url: "https://x.invalid/first.jpg" },
                      { entryType: "largest-contentful-paint", ...entry }],
        })""",
        [lcp_entry, value],
    )
    _hide(browser_page)
    (beacon,) = [b["payload"] for b in _beacons(browser_page)]
    assert beacon["value"] == value
    assert beacon["parts"] == parts
    assert sum(parts.values()) == value
    assert (beacon["lh"], beacon["lc"]) == (host, cache)
    for fragment in ("private-name", "uploads", "example.invalid", "x.invalid", "base64", "http"):
        assert fragment not in str(beacon)


@pytest.mark.e2e
@pytest.mark.parametrize("metric,navigation", [
    ({"name": "LCP", "value": 900, "navigationType": "back-forward-cache", "entries": []}, _LCP_NAV),
    ({"name": "LCP", "value": 900, "navigationType": "navigate", "entries": []}, _LCP_NAV),
    ({"name": "LCP", "value": 900, "navigationType": "navigate",
      "entries": [{"entryType": "largest-contentful-paint", "url": ""}]}, None),
])
def test_lcp_without_entries_sends_no_parts_or_classes(browser_page, metric, navigation):
    _install_vitals_harness(browser_page)
    _stub_performance(browser_page, navigation, [])
    browser_page.evaluate("metric => window.vitalCallbacks.LCP(metric)", metric)
    _hide(browser_page)
    (beacon,) = [b["payload"] for b in _beacons(browser_page)]
    assert not {"parts", "lh", "lc"} & set(beacon)


@pytest.mark.e2e
@pytest.mark.parametrize("navigation,now", [
    ({"activationStart": 0, "responseStart": 0}, 60000),     # no response time
    ({"activationStart": 0, "responseStart": 5000}, 3000),   # in the future (web-vitals #275)
])
def test_lcp_with_an_invalid_navigation_entry_sends_no_parts(browser_page, navigation, now):
    # web-vitals 6.2.2 ignores such an entry (getNavigationEntry); the page
    # sends no parts rather than a TTFB part larger than LCP itself.
    _install_vitals_harness(browser_page)
    _stub_performance(browser_page, navigation, [
        {"name": _CDN_IMAGE, "requestStart": 900, "startTime": 850, "responseEnd": 1500,
         "transferSize": 30000, "encodedBodySize": 29700, "decodedBodySize": 29700}], now=now)
    browser_page.evaluate(
        """image => window.vitalCallbacks.LCP({ name: "LCP", value: 2000, navigationType: "navigate",
            entries: [{ entryType: "largest-contentful-paint", url: image }] })""",
        _CDN_IMAGE,
    )
    _hide(browser_page)
    (beacon,) = [b["payload"] for b in _beacons(browser_page)]
    assert beacon["value"] == 2000
    assert not {"parts", "lh", "lc"} & set(beacon)


@pytest.mark.e2e
def test_lcp_uses_the_last_resource_entry_for_its_url(browser_page):
    # Like the library's findLast: a refetch of the same URL wins.
    _install_vitals_harness(browser_page)
    _stub_performance(browser_page, _LCP_NAV, [
        {"name": _CDN_IMAGE, "requestStart": 450, "startTime": 450, "responseEnd": 700,
         "transferSize": 30000, "encodedBodySize": 29700, "decodedBodySize": 29700},
        {"name": _CDN_IMAGE, "requestStart": 1000, "startTime": 1000, "responseEnd": 1200,
         "transferSize": 0, "encodedBodySize": 29700, "decodedBodySize": 29700},
    ])
    browser_page.evaluate(
        """image => window.vitalCallbacks.LCP({ name: "LCP", value: 1600, navigationType: "navigate",
            entries: [{ entryType: "largest-contentful-paint", url: image }] })""",
        _CDN_IMAGE,
    )
    _hide(browser_page)
    (beacon,) = [b["payload"] for b in _beacons(browser_page)]
    assert beacon["parts"] == {"ttfb": 400, "load_delay": 600, "load_duration": 200,
                               "render_delay": 400}
    assert (beacon["lh"], beacon["lc"]) == ("cdn2", "hit")


@pytest.mark.e2e
def test_lcp_image_from_the_page_host_is_self(browser_page, live_server):
    browser_page.goto(f"{live_server}/static/js/site_analytics.js")
    _install_vitals_harness(browser_page)
    image = f"{live_server}/static/img/x.png"
    _stub_performance(browser_page, _LCP_NAV, [
        {"name": image, "requestStart": 500, "startTime": 450, "responseEnd": 600,
         "transferSize": 2000, "encodedBodySize": 1700, "decodedBodySize": 1700}])
    browser_page.evaluate(
        """image => window.vitalCallbacks.LCP({ name: "LCP", value: 800, navigationType: "navigate",
            entries: [{ entryType: "largest-contentful-paint", url: image }] })""",
        image,
    )
    _hide(browser_page)
    (beacon,) = [b["payload"] for b in _beacons(browser_page)]
    assert (beacon["lh"], beacon["lc"]) == ("self", "network")
