"""Measurement-definition-2 integrity of first-party Web Vitals.

Covers final-value replacement with a per-visit nonce, the bounded marginal
dimensions, the explicit overflow bucket, the field report, the admin
export used by ``scripts/perf/field_report.py`` and field population 2
(automated browsers kept out of the histograms and counted instead).
"""

from datetime import datetime, timedelta, timezone

import pytest

from mielenosoitukset_fi.utils import site_analytics, web_vitals_dedupe, web_vitals_report

NONCE = "0123456789abcdef0123456789abcdef"
OTHER_NONCE = "fedcba9876543210fedcba9876543210"
MOBILE_UA = "Mozilla/5.0 (Linux; Android 13; Mobile) Chrome/124"
DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124"
BUILD_SHA = "96d027cb1234567890abcdef1234567890abcdef"
# 12:30 in Helsinki (UTC+2 in December).
NOON = datetime(2026, 12, 11, 10, 30, tzinfo=timezone.utc)


class _Request:
    def __init__(self, path="/tag/example", user_agent=MOBILE_UA, sec_ch_ua=None):
        self.headers = {"Referer": f"http://localhost{path}", "User-Agent": user_agent}
        if sec_ch_ua is not None:
            self.headers["Sec-CH-UA"] = sec_ch_ua
        self.host = "localhost"


@pytest.fixture
def store(app):
    memory = web_vitals_dedupe.InMemoryVitalDedupeStore()
    web_vitals_dedupe.set_store_for_tests(memory)
    app.config["BUILD_SHA"] = BUILD_SHA
    yield memory
    web_vitals_dedupe.set_store_for_tests(None)


def _record(app, payload, when=NOON, **request):
    with app.app_context():
        return site_analytics.record_web_vital(payload, request=_Request(**request), when=when)


def _doc(db, metric, device="mobile", date="2026-12-11", page_type="tag"):
    return db[site_analytics.WEB_VITALS_COLLECTION].find_one(
        {"date": date, "page_type": page_type, "device": device, "metric": metric}
    )


def _beacon(metric, value, seq=1, nonce=NONCE, **extra):
    return {"metric": metric, "value": value, "nonce": nonce, "seq": seq, **extra}


def test_legacy_beacon_without_nonce_is_counted_once_as_definition_1(app, db, seeded_data, store):
    assert _record(app, {"metric": "LCP", "value": 1234})

    document = _doc(db, "LCP")
    assert document["count"] == 1
    assert document["defs"] == {"v1": 1}
    assert document["histogram"] == {"b024": 1}
    assert document["by"]["nav"] == {"unknown": {"b024": 1}}
    assert document["by"]["release"] == {BUILD_SHA[:12]: {"b024": 1}}
    assert document["by"]["hour"] == {"12": {"b024": 1}}
    assert document["by"]["def"] == {"v1": {"b024": 1}}


def test_first_beacon_stores_bounded_marginals(app, db, seeded_data, store):
    assert _record(app, _beacon("LCP", 820, nav="back-forward-cache", ect="3g"))

    document = _doc(db, "LCP")
    assert document["count"] == 1
    assert document["defs"] == {"v2": 1}
    assert document["histogram"] == {"b016": 1}
    assert document["by"]["nav"] == {"back-forward-cache": {"b016": 1}}
    assert document["by"]["ect"] == {"3g": {"b016": 1}}
    assert set(document["release_seen"]) == {BUILD_SHA[:12]}
    for forbidden in ("nonce", "seq", "id", "url", "path", "visitor", "session"):
        assert forbidden not in document


def test_replacement_moves_the_sample_instead_of_adding_one(app, db, seeded_data, store):
    assert _record(app, _beacon("CLS", 0.05, nav="navigate", ect="4g"))
    assert _record(app, _beacon("CLS", 0.31, seq=2, nav="reload", ect="2g"))

    document = _doc(db, "CLS")
    assert document["count"] == 1
    assert document["sum"] == pytest.approx(0.31)
    assert document["histogram"] == {"b004": 0, "b030": 1}
    # The replacement keeps the first beacon's dimensions.
    assert document["by"]["nav"] == {"navigate": {"b004": 0, "b030": 1}}
    assert document["by"]["ect"] == {"4g": {"b004": 0, "b030": 1}}
    assert document["quality"] == {"replaced": 1}
    assert document["defs"] == {"v2": 1}
    assert document["by"]["def"] == {"v2": {"b004": 0, "b030": 1}}

    summary = web_vitals_report.summarize("CLS", document["histogram"], 1, document["sum"])
    assert summary["n"] == 1
    assert summary["p50"]["value"] == 0.31


def test_stale_duplicate_and_orphaned_beacons_are_counted_but_not_sampled(
    app, db, seeded_data, store
):
    assert _record(app, _beacon("INP", 120))
    assert _record(app, _beacon("INP", 380, seq=3))
    assert not _record(app, _beacon("INP", 250, seq=2))  # arrived out of order
    assert not _record(app, _beacon("INP", 380, seq=3))  # duplicate delivery
    assert not _record(app, _beacon("INP", 900, seq=2, nonce=OTHER_NONCE))  # no first beacon

    document = _doc(db, "INP")
    assert document["count"] == 1
    assert document["histogram"] == {"b002": 0, "b007": 1}
    assert document["quality"] == {
        "replaced": 1, "replacement_stale": 2, "replacement_orphaned": 1,
    }


def test_replacement_after_midnight_updates_the_original_day(app, db, seeded_data, store):
    late = datetime(2026, 12, 11, 21, 50, tzinfo=timezone.utc)  # 23:50 Helsinki
    assert _record(app, _beacon("CLS", 0.02), when=late)
    assert _record(app, _beacon("CLS", 0.2, seq=2), when=late + timedelta(minutes=20))

    assert _doc(db, "CLS")["histogram"] == {"b001": 0, "b019": 1}
    assert _doc(db, "CLS")["by"]["hour"] == {"23": {"b001": 0, "b019": 1}}
    assert _doc(db, "CLS", date="2026-12-12") is None


def test_replacement_never_drives_a_bucket_negative(app, db, seeded_data, store):
    assert _record(app, _beacon("CLS", 0.05))
    db[site_analytics.WEB_VITALS_COLLECTION].update_one(
        {"metric": "CLS"}, {"$set": {"histogram.b004": 0}}
    )

    assert not _record(app, _beacon("CLS", 0.5, seq=2))
    document = _doc(db, "CLS")
    assert document["histogram"] == {"b004": 0}
    assert document["quality"] == {"replacement_unmatched": 1}


def test_unavailable_dedupe_store_counts_first_values_once(app, db, seeded_data):
    web_vitals_dedupe.set_store_for_tests(None)
    try:
        assert _record(app, _beacon("CLS", 0.05))
        assert not _record(app, _beacon("CLS", 0.4, seq=2))
    finally:
        web_vitals_dedupe.set_store_for_tests(None)

    document = _doc(db, "CLS")
    assert document["count"] == 1
    assert document["histogram"] == {"b004": 1}
    assert document["quality"] == {"dedupe_unavailable": 2}


def test_a_failing_redis_store_falls_back_and_is_retried_later(app, db, seeded_data):
    class _Broken:
        def claim(self, *args):
            raise web_vitals_dedupe.DedupeUnavailable("ConnectionError")

    web_vitals_dedupe.set_store_for_tests(_Broken())
    try:
        assert _record(app, _beacon("TTFB", 300))
        assert web_vitals_dedupe.get_store() is None
    finally:
        web_vitals_dedupe.set_store_for_tests(None)
    assert _doc(db, "TTFB")["count"] == 1


def test_values_above_the_top_bucket_use_an_explicit_overflow_bucket(
    app, db, seeded_data, store
):
    assert _record(app, _beacon("TTFB", 60001))
    assert _record(app, _beacon("CLS", 6.5))
    assert not _record(app, _beacon("LCP", 600001))
    assert not _record(app, _beacon("CLS", 101))

    ttfb = _doc(db, "TTFB")
    assert ttfb["histogram"] == {"b123": 1}
    assert ttfb["quality"] == {"overflow": 1}
    assert _doc(db, "CLS")["histogram"] == {"b140": 1}
    assert _doc(db, "CLS")["quality"] == {"overflow": 1, "over_ceiling": 1}
    lcp = _doc(db, "LCP")
    assert "count" not in lcp and "histogram" not in lcp
    assert lcp["quality"] == {"over_ceiling": 1}

    summary = web_vitals_report.summarize("TTFB", ttfb["histogram"], 1, ttfb["sum"])
    assert summary["overflow_count"] == 1
    assert summary["p50"] == {
        "value": 60000, "overflow": True, "ci_low": 60000, "ci_high": None,
        "claimable": False, "min_samples": 100,
    }


def test_replacement_into_and_out_of_overflow_keeps_the_counter_exact(
    app, db, seeded_data, store
):
    assert _record(app, _beacon("INP", 70000))
    assert _record(app, _beacon("INP", 300, seq=2))

    document = _doc(db, "INP")
    assert document["histogram"] == {"b123": 0, "b005": 1}
    assert document["quality"] == {"overflow": 0, "replaced": 1}


def test_untrusted_dimension_values_cannot_inject_field_paths(app, db, seeded_data, store):
    app.config["BUILD_SHA"] = "not-a-sha$.evil"
    assert _record(app, _beacon(
        "TTFB", 410, nav="navigate.$where", ect="4g.hacked",
        parts={"dns": 12, "request": 300, "$set": 5, "connection": "fast", "cache": -1},
    ))

    document = _doc(db, "TTFB")
    assert document["by"]["nav"] == {"other": {"b008": 1}}
    assert document["by"]["ect"] == {"other": {"b008": 1}}
    assert document["by"]["release"] == {"unknown": {"b008": 1}}
    assert document["parts"] == {"dns": {"b002": 1}, "request": {"b009": 1}}
    assert "release_seen" in document


@pytest.mark.parametrize("bad", ["ABCDEF0123456789ABCDEF0123456789", "short", 12, None])
def test_invalid_nonces_fall_back_to_single_counting(app, db, seeded_data, store, bad):
    assert _record(app, {"metric": "LCP", "value": 900, "nonce": bad, "seq": 1})
    assert _record(app, {"metric": "LCP", "value": 950, "nonce": bad, "seq": 2})
    assert _doc(db, "LCP")["defs"] == {"v1": 2}


def test_quantile_interval_shares_and_minimum_flags():
    histogram = {"b003": 60, "b015": 30, "b035": 8, "b080": 2}  # 200, 800, 1800, 4050 ms
    summary = web_vitals_report.summarize("TTFB", histogram, 100, 60 * 180 + 30 * 700)

    assert summary["n"] == 100
    assert summary["p50"] == {
        "value": 200, "overflow": False, "ci_low": 150, "ci_high": 200,
        "claimable": True, "min_samples": 100,
    }
    assert summary["p95"]["value"] == 1800
    assert summary["p95"]["claimable"] is False
    assert summary["p99"]["value"] == 4050
    assert summary["shares"] == {"good": 0.9, "needs_improvement": 0.08, "poor": 0.02}
    assert summary["mean"] == pytest.approx(318.0)


def test_field_report_rolling_24h_uses_hour_marginals(app, db, seeded_data, store, monkeypatch):
    now = datetime(2026, 12, 11, 12, 30)
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: now)
    yesterday_early = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)   # 10:00, outside
    yesterday_late = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)   # 22:00, inside
    for when, value in ((yesterday_early, 100), (yesterday_late, 900), (NOON, 1600)):
        _record(app, {"metric": "TTFB", "value": value}, when=when, user_agent=DESKTOP_UA)
    db[site_analytics.WEB_VITALS_COLLECTION].insert_one({
        "date": "2026-12-11", "page_type": "index", "device": "desktop", "metric": "TTFB",
        "count": 1, "sum": 50.0, "histogram": {"b000": 1},
    })  # a definition-1 document without hour marginals

    report = web_vitals_report.field_report()
    rolling = report["windows"]["24h"]["segments"]["desktop"]["TTFB"]
    assert rolling["n"] == 2
    assert rolling["mean"] is None
    assert report["windows"]["24h"]["complete"] is False
    week = report["windows"]["7d"]["segments"]["desktop"]["TTFB"]
    assert week["n"] == 4
    assert week["mean"] == pytest.approx((100 + 900 + 1600 + 50) / 4)
    assert report["windows"]["7d"]["segments"]["mobile"]["TTFB"]["n"] == 0
    assert report["windows"]["7d"]["segments"]["mobile"]["TTFB"]["p50"] is None


def test_cls_and_inp_percentiles_use_only_definition_2_samples(
    app, db, seeded_data, store, monkeypatch
):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    # Deploy day: a page opened before the deploy sends a definition-1 value,
    # newer pages send definition-2 values into the same daily document.
    _record(app, {"metric": "CLS", "value": 0.02})
    _record(app, {"metric": "TTFB", "value": 300})
    _record(app, _beacon("CLS", 0.3))
    _record(app, _beacon("CLS", 0.4, nonce=OTHER_NONCE))
    _record(app, _beacon("TTFB", 500, nonce=OTHER_NONCE))
    db[site_analytics.WEB_VITALS_COLLECTION].insert_one({
        "date": "2026-12-05", "page_type": "tag", "device": "mobile", "metric": "CLS",
        "count": 3, "sum": 0.03, "histogram": {"b000": 3},
    })  # written before definition 2: no "by" at all

    report = web_vitals_report.field_report()
    cls = report["windows"]["7d"]["segments"]["mobile"]["CLS"]
    assert cls["n"] == 2
    assert cls["excluded_samples"] == 4
    assert cls["definition"] == 2
    assert cls["mean"] is None
    assert cls["p50"]["value"] == 0.3
    ttfb = report["windows"]["7d"]["segments"]["mobile"]["TTFB"]
    assert ttfb["n"] == 2 and "excluded_samples" not in ttfb
    assert ttfb["mean"] == pytest.approx(400)
    rolling = report["windows"]["24h"]["segments"]["mobile"]["CLS"]
    assert rolling["mixed_definitions"] is True
    assert rolling["n"] == 3


def test_data_quality_compares_samples_with_pageviews(app, db, seeded_data, store, monkeypatch):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    for _ in range(4):
        site_analytics.increment_counter(
            page_type="tag", resource_id="x", device="mobile", when=NOON
        )
    site_analytics.increment_counter(event="external_link", device="mobile", when=NOON)
    _record(app, _beacon("TTFB", 200))
    _record(app, _beacon("CLS", 0.01))
    _record(app, _beacon("TTFB", 70000, nonce=OTHER_NONCE))

    quality = web_vitals_report.data_quality(days=7)
    row = next(r for r in quality["rows"] if (r["page_type"], r["device"]) == ("tag", "mobile"))
    assert row["pageviews"] == 4
    assert row["samples"] == {"TTFB": 2, "LCP": 0, "INP": 0, "CLS": 1}
    assert row["ttfb_per_pageview"] == 0.5
    assert row["cls_per_ttfb"] == 0.5
    assert row["quality"]["overflow"] == 1
    assert quality["definitions"] == {"v2": 3}
    assert quality["definition_markers"] == [{"definition": 2, "first_date": "2026-12-11"}]
    assert quality["releases"][0]["release"] == BUILD_SHA[:12]


def test_export_requires_analytics_permission(client, user_client):
    assert client.get("/admin/analytics/vitals/export.json").status_code in {302, 401, 403}
    assert user_client.get("/admin/analytics/vitals/export.json").status_code in {302, 401, 403}


def test_export_returns_aggregates_and_bucket_definitions(
    app, admin_client, db, seeded_data, store
):
    _record(app, _beacon("LCP", 1700, nav="navigate", ect="4g"), when=datetime.now(timezone.utc))

    response = admin_client.get("/admin/analytics/vitals/export.json?days=7")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    data = response.get_json()
    assert data["schema"] == 2
    assert data["definition"] == 2
    assert len(data["boundaries"]["ms"]) == 123
    assert data["overflow_key"] == {"ms": "b123", "cls": "b140", "ttfb_parts": "b020"}
    assert len(data["vitals"]) == 1
    row = data["vitals"][0]
    assert row["metric"] == "LCP" and row["histogram"] == {"b033": 1}
    for forbidden in ("_id", "expires_at", "last_seen_at"):
        assert forbidden not in row
    assert set(data["report"]["windows"]) == {"24h", "7d", "28d"}
    assert set(data["report"]["windows"]["7d"]["segments"]) == {"mobile", "desktop", "tablet"}
    assert "rows" in data["data_quality"]


def test_export_window_is_capped(app, admin_client, seeded_data, monkeypatch):
    seen = {}

    def fake_export(days):
        seen["days"] = days
        return {"schema": 2}

    monkeypatch.setattr(web_vitals_report, "export", fake_export)
    assert admin_client.get("/admin/analytics/vitals/export.json?days=400").status_code == 200
    assert seen["days"] == web_vitals_report.EXPORT_MAX_DAYS == 90
    assert admin_client.get("/admin/analytics/vitals/export.json?days=abc").status_code == 200
    assert seen["days"] == 28


def test_in_memory_store_expires_records_after_the_dedupe_window():
    now = [0.0]
    memory = web_vitals_dedupe.InMemoryVitalDedupeStore(ttl=10, clock=lambda: now[0])
    key = web_vitals_dedupe.dedupe_key(NONCE, "CLS")

    assert memory.claim(key, 1, "b004", 0.05, {"d": "2026-12-11"}) == ("new", None)
    now[0] = 9
    status, previous = memory.claim(key, 2, "b010", 0.1, {"d": "2026-12-12"})
    assert status == "replace"
    assert previous == {"d": "2026-12-11", "b": "b004", "x": 0.05}
    now[0] = 30
    assert memory.claim(key, 3, "b020", 0.2, {"d": "2026-12-12"}) == ("orphan", None)
    assert NONCE not in key


def test_redis_store_decodes_script_results():
    calls = []

    class _Script:
        def __init__(self, replies):
            self.replies = replies

        def __call__(self, keys, args):
            calls.append((keys, args))
            return self.replies.pop(0)

    class _Client:
        def register_script(self, source):
            assert "redis.call('SET'" in source
            return _Script([
                [b"new", b"", b"", b""],
                [b"replace", b"b004", b"0.05", b'{"d":"2026-12-11","n":"navigate"}'],
                [b"stale", b"", b"", b""],
            ])

    redis_store = web_vitals_dedupe.RedisVitalDedupeStore(_Client(), ttl=60)
    assert redis_store.claim("k", 1, "b004", 0.05, {"d": "2026-12-11"}) == ("new", None)
    assert redis_store.claim("k", 2, "b030", 0.31, {"d": "2026-12-12"}) == (
        "replace", {"d": "2026-12-11", "n": "navigate", "b": "b004", "x": 0.05},
    )
    assert redis_store.claim("k", 2, "b030", 0.31, {}) == ("stale", None)
    assert calls[0][1] == [1, "b004", "0.05", '{"d":"2026-12-11"}', 60]


def test_redis_claim_script_against_a_real_server_when_configured():
    """Runs only when MOSO_TEST_REDIS_URL points at a disposable Redis."""
    import os

    url = os.environ.get("MOSO_TEST_REDIS_URL")
    redis = pytest.importorskip("redis") if url else None
    if not url:
        pytest.skip("MOSO_TEST_REDIS_URL is not set")
    client = redis.Redis.from_url(url)
    redis_store = web_vitals_dedupe.RedisVitalDedupeStore(client, ttl=5)
    key = web_vitals_dedupe.dedupe_key(NONCE, "CLS")
    client.delete(key)
    try:
        assert redis_store.claim(key, 1, "b004", 0.05, {"d": "2026-12-11", "n": "navigate"}) == ("new", None)
        assert redis_store.claim(key, 1, "b004", 0.05, {}) == ("stale", None)
        assert redis_store.claim(key, 3, "b030", 0.31, {"d": "2026-12-12"}) == (
            "replace", {"d": "2026-12-11", "n": "navigate", "b": "b004", "x": 0.05},
        )
        assert redis_store.claim(key, 2, "b010", 0.1, {}) == ("stale", None)
        assert 0 < client.ttl(key) <= 5
        orphan = web_vitals_dedupe.dedupe_key(OTHER_NONCE, "INP")
        assert redis_store.claim(orphan, 2, "b001", 60.0, {}) == ("orphan", None)
        assert not client.exists(orphan)
    finally:
        client.delete(key)


# --- Field population 2: automated browsers ---------------------------------

# The exact user agent of the crawler found in December 2026. Real Linux
# desktops send the same string, so it alone must never exclude a sample.
LINUX_CHROME_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/145.0.0.0 Safari/537.36"
)


def _quality(db, metric="TTFB", device="mobile"):
    return (_doc(db, metric, device=device) or {}).get("quality", {})


def test_a_plain_linux_chrome_user_agent_is_not_treated_as_automation(app, db, seeded_data, store):
    assert _record(app, _beacon("TTFB", 300), user_agent=LINUX_CHROME_UA)
    doc = _doc(db, "TTFB", device="desktop")
    assert doc["count"] == 1
    assert doc["pop"] == {"v2": 1}
    assert "automated" not in doc.get("quality", {})


@pytest.mark.parametrize("payload_extra,request_extra,counter", [
    ({"auto": "wd"}, {}, "automation_wd"),
    ({"auto": "hb"}, {}, "automation_hb"),
    ({}, {"sec_ch_ua": '"Chromium";v="145", "HeadlessChrome";v="145", "Not.A/Brand";v="99"'},
     "automation_hh"),
])
def test_strong_automation_signals_keep_the_visit_out_and_count_it_once(
    app, db, seeded_data, store, payload_extra, request_extra, counter
):
    assert not _record(app, _beacon("CLS", 0.2, **payload_extra), **request_extra)
    # The visit's later replacement is excluded too and not counted again.
    assert not _record(app, _beacon("CLS", 0.4, seq=2, **payload_extra), **request_extra)
    doc = _doc(db, "CLS")
    assert doc.get("count", 0) == 0
    assert not doc.get("histogram")
    assert doc["quality"] == {"automated": 1, counter: 1}
    # An excluded visit never claims a dedupe key, so nothing can be replaced.
    assert store.claim(web_vitals_dedupe.dedupe_key(NONCE, "CLS"), 1, "b001", 0.0, {})[0] == "new"


def test_definition_1_beacons_from_automation_are_excluded_and_counted(app, db, seeded_data, store):
    assert not _record(app, {"metric": "LCP", "value": 1800, "auto": "wd"})
    assert _quality(db, "LCP") == {"automated": 1, "automation_wd": 1}


def test_weak_signals_are_counted_but_the_sample_is_kept(app, db, seeded_data, store):
    assert _record(app, _beacon("TTFB", 250, auto="nd,pm"))
    doc = _doc(db, "TTFB")
    assert doc["count"] == 1
    assert doc["quality"] == {"automation_nd": 1, "automation_pm": 1}
    # A replacement of the same visit does not count the signals again.
    assert _record(app, _beacon("TTFB", 260, seq=2, auto="nd,pm"))
    assert _doc(db, "TTFB")["quality"] == {"automation_nd": 1, "automation_pm": 1, "replaced": 1}


def test_observe_only_mode_records_automation_and_still_counts_it(app, db, seeded_data, store):
    app.config["WEB_VITALS_EXCLUDE_AUTOMATED"] = False
    assert _record(app, _beacon("TTFB", 300, auto="wd"))
    doc = _doc(db, "TTFB")
    assert doc["count"] == 1
    assert doc["quality"] == {"automated": 1, "automation_wd": 1}
    # Without the filter the sample belongs to the older field population.
    assert "pop" not in doc


@pytest.mark.parametrize("auto", ["hh", "wd;hb", "x" * 40, 7, ["wd"], "WD"])
def test_unknown_or_malformed_signal_codes_are_ignored(app, db, seeded_data, store, auto):
    assert _record(app, _beacon("TTFB", 300, auto=auto))
    doc = _doc(db, "TTFB")
    assert doc["count"] == 1
    assert "quality" not in doc


def test_report_and_export_carry_automation_counts_and_the_population_marker(
    app, db, seeded_data, store, monkeypatch
):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    _record(app, _beacon("TTFB", 300))
    _record(app, _beacon("TTFB", 900, nonce=OTHER_NONCE, auto="wd"), user_agent=DESKTOP_UA)
    quality = web_vitals_report.data_quality(days=7)
    desktop = next(r for r in quality["rows"] if (r["page_type"], r["device"]) == ("tag", "desktop"))
    assert desktop["samples"]["TTFB"] == 0
    assert desktop["quality"]["automated"] == 1
    assert desktop["quality"]["automation_wd"] == 1
    assert quality["totals"]["automated"] == 1
    assert quality["population_markers"] == [{"population": 2, "first_date": "2026-12-11"}]
    with app.app_context():
        payload = web_vitals_report.export(days=7, now=datetime(2026, 12, 11, 12, 30))
    assert payload["population"] == site_analytics.WEB_VITALS_POPULATION == 2
    assert payload["population_markers"] == [{"population": 2, "first_date": "2026-12-11"}]
    mobile = next(row for row in payload["vitals"] if row["device"] == "mobile")
    assert mobile["pop"] == {"v2": 1}
