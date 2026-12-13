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
    # Without a record only the first value counts: that is definition 1.
    assert document["defs"] == {"v1": 1}
    assert document["by"]["def"] == {"v1": {"b004": 1}}


def test_a_failing_redis_store_falls_back_and_is_retried_later(app, db, seeded_data):
    released = []

    class _Broken:
        def claim(self, *args):
            raise web_vitals_dedupe.DedupeUnavailable("ConnectionError")

        def release(self, key, seq):
            released.append(seq)
            return False

    web_vitals_dedupe.set_store_for_tests(_Broken())
    try:
        assert _record(app, _beacon("CLS", 0.05))
        assert web_vitals_dedupe.get_store() is None
    finally:
        web_vitals_dedupe.set_store_for_tests(None)
    assert _doc(db, "CLS")["count"] == 1
    assert _doc(db, "CLS")["defs"] == {"v1": 1}
    # The claim may have run before the error: it is released, best effort.
    assert released == [1]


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


def test_replacement_out_of_overflow_never_drives_the_counter_negative(
    app, db, seeded_data, store
):
    assert _record(app, _beacon("INP", 70000))
    db[site_analytics.WEB_VITALS_COLLECTION].update_one(
        {"metric": "INP"}, {"$set": {"quality.overflow": 0}}
    )

    assert not _record(app, _beacon("INP", 300, seq=2))
    document = _doc(db, "INP")
    assert document["histogram"] == {"b123": 1}
    assert document["quality"] == {"overflow": 0, "replacement_unmatched": 1}


def test_replacement_within_one_bucket_changes_only_the_sum(app, db, seeded_data, store):
    assert _record(app, _beacon("CLS", 0.052, nav="navigate", ect="4g"))
    assert _record(app, _beacon("CLS", 0.058, seq=2, nav="navigate", ect="4g"))

    document = _doc(db, "CLS")
    assert document["count"] == 1
    assert document["sum"] == pytest.approx(0.058)
    assert document["histogram"] == {"b005": 1}
    assert document["by"]["nav"] == {"navigate": {"b005": 1}}
    assert document["by"]["def"] == {"v2": {"b005": 1}}
    assert document["quality"] == {"replaced": 1}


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


@pytest.mark.parametrize("payload", [
    {"nonce": "ABCDEF0123456789ABCDEF0123456789", "seq": 1},
    {"nonce": "short", "seq": 1},
    {"nonce": 12, "seq": 1},
    {"nonce": None, "seq": 1},
    {"seq": 2},
    {"nonce": NONCE},
    {"nonce": NONCE, "seq": 0},
    {"nonce": NONCE, "seq": 1001},
    {"nonce": NONCE, "seq": True},
    {"nonce": NONCE, "seq": "1"},
])
def test_invalid_nonce_or_sequence_is_rejected_and_counted(app, db, seeded_data, store, payload):
    """A broken sequence is not counted as a new sample next to the visit's
    valid beacons (a double count); it is rejected and counted."""
    assert not _record(app, {"metric": "CLS", "value": 0.1, **payload})
    document = _doc(db, "CLS")
    assert document["quality"] == {"bad_sequence": 1}
    assert not document.get("count")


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


def test_export_refuses_an_admin_without_the_analytics_permission(app, db, seeded_data):
    from tests.conftest import ALL_PERMISSIONS, _client_for_user

    db.users.update_one(
        {"_id": seeded_data["admin_id"]},
        {"$set": {"global_admin": False,
                  "global_permissions": [name for name in ALL_PERMISSIONS
                                         if name != "VIEW_ANALYTICS"]}},
    )
    response = _client_for_user(app, seeded_data["admin_id"]).get(
        "/admin/analytics/vitals/export.json"
    )
    assert response.status_code == 403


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
            if "redis.call('DEL'" in source:
                return _Script([1])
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
    assert calls[0][0] == ["k", web_vitals_dedupe.counter_key()]
    assert calls[0][1] == [
        1, "b004", "0.05", '{"d":"2026-12-11"}', 60,
        web_vitals_dedupe.MAX_NEW_PER_HOUR, web_vitals_dedupe.DEDUPE_TTL_SECONDS + 3600,
    ]


def _test_redis_url():
    """A disposable Redis: MOSO_TEST_REDIS_URL, else CI's test service (DB 15)."""
    import os

    if os.environ.get("MOSO_TEST_REDIS_URL"):
        return os.environ["MOSO_TEST_REDIS_URL"]
    host = os.environ.get("TEST_REDIS_HOST")
    if host:
        return f"redis://{host}:{os.environ.get('TEST_REDIS_PORT', '6379')}/15"
    return None


def test_redis_claim_script_against_a_real_server_when_configured():
    """Runs only when MOSO_TEST_REDIS_URL points at a disposable Redis."""
    import os

    url = _test_redis_url()
    redis = pytest.importorskip("redis") if url else None
    if not url:
        pytest.skip("no disposable Redis (MOSO_TEST_REDIS_URL or TEST_REDIS_HOST)")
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
        # Release deletes only while the record still holds the claimed seq.
        assert redis_store.release(key, 2) is False and client.exists(key)
        assert redis_store.release(key, 3) is True and not client.exists(key)
        assert redis_store.claim(key, 4, "b010", 0.1, {}) == ("orphan", None)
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
    assert _record(app, _beacon("CLS", 0.05, auto="nd,pm"))
    doc = _doc(db, "CLS")
    assert doc["count"] == 1
    assert doc["quality"] == {"automation_nd": 1, "automation_pm": 1}
    # A replacement of the same visit does not count the signals again.
    assert _record(app, _beacon("CLS", 0.06, seq=2, auto="nd,pm"))
    assert _doc(db, "CLS")["quality"] == {"automation_nd": 1, "automation_pm": 1, "replaced": 1}


def test_observe_only_mode_records_automation_and_still_counts_it(app, db, seeded_data, store):
    app.config["WEB_VITALS_EXCLUDE_AUTOMATED"] = False
    assert _record(app, _beacon("TTFB", 300, auto="wd"))
    doc = _doc(db, "TTFB")
    assert doc["count"] == 1
    assert doc["quality"] == {"automated": 1, "automation_wd": 1}
    # Without the filter the sample belongs to field population 1.
    assert doc["pop"] == {"v1": 1}


@pytest.mark.parametrize("auto", ["hh", "wd;hb", "x" * 40, 7, ["wd"], "WD"])
def test_unknown_or_malformed_signal_codes_are_ignored(app, db, seeded_data, store, auto):
    assert _record(app, _beacon("TTFB", 300, auto=auto))
    doc = _doc(db, "TTFB")
    assert doc["count"] == 1
    assert "quality" not in doc


@pytest.mark.parametrize("user_agent", [
    LINUX_CHROME_UA + " moso-velocity-lab/velocity-rum",
    LINUX_CHROME_UA + " VelocityLab/1.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/145.0.0.0 Safari/537.36 velocity-critpath",
])
def test_our_lab_user_agents_are_a_strong_signal(app, db, seeded_data, store, user_agent):
    assert not _record(app, _beacon("LCP", 1800), user_agent=user_agent)
    doc = _doc(db, "LCP", device="desktop")
    assert doc.get("count", 0) == 0
    assert doc["quality"] == {"automated": 1, "automation_lu": 1}


@pytest.mark.parametrize("user_agent", [
    LINUX_CHROME_UA.replace("Chrome/", "HeadlessChrome/"),
    "Mozilla/5.0 (compatible; ShapBot/0.1.0; +https://example.invalid/bot)",
    "Mozilla/5.0 (compatible; ExampleCrawler/2.0)",
    "Mozilla/5.0 (compatible; ExampleSpider/1.0)",
])
def test_self_declared_bots_and_headless_user_agents_never_reach_the_collection(
    app, db, seeded_data, store, user_agent
):
    assert not _record(app, _beacon("LCP", 1800), user_agent=user_agent)
    assert db[site_analytics.WEB_VITALS_COLLECTION].count_documents({}) == 0


def test_only_codes_are_stored_never_the_user_agent_or_client_hints(app, db, seeded_data, store):
    user_agent = LINUX_CHROME_UA + " Distinctive/9.8.7 moso-velocity-lab/velocity-rum"
    hint = '"Chromium";v="145", "HeadlessChrome";v="145", "Distinct.Brand";v="42"'
    _record(app, _beacon("CLS", 0.1), user_agent=user_agent, sec_ch_ua=hint)
    _record(app, _beacon("CLS", 0.1, nonce=OTHER_NONCE, auto="nd,pm"),
            user_agent=LINUX_CHROME_UA + " Distinctive/9.8.7")
    stored = repr(list(db[site_analytics.WEB_VITALS_COLLECTION].find({}, {"_id": 0})))
    for fragment in ("Distinctive", "9.8.7", "Distinct.Brand", "HeadlessChrome", "velocity-lab",
                     "X11", "Linux", "Chrome/145", "Chromium"):
        assert fragment not in stored
    quality = {}
    for document in db[site_analytics.WEB_VITALS_COLLECTION].find():
        for name, number in (document.get("quality") or {}).items():
            assert isinstance(number, int)
            quality[name] = quality.get(name, 0) + number
    assert set(quality) <= set(web_vitals_report.QUALITY_COUNTERS)
    assert quality == {"automated": 1, "automation_hh": 1, "automation_lu": 1,
                       "automation_nd": 1, "automation_pm": 1}


def test_an_excluded_visit_is_counted_as_automated_not_over_the_ceiling(
    app, db, seeded_data, store
):
    assert not _record(app, _beacon("LCP", 700_000, auto="wd"))
    assert _quality(db, "LCP") == {"automated": 1, "automation_wd": 1}


@pytest.mark.parametrize("setting,expected", [
    ("false", False), ("0", False), (" Off ", False), ("no", False),
    ("true", True), ("yes", True), (False, False), (True, True),
])
def test_the_exclude_setting_accepts_quoted_values(app, setting, expected):
    app.config["WEB_VITALS_EXCLUDE_AUTOMATED"] = setting
    with app.app_context():
        assert site_analytics._web_vitals_exclude_automated() is expected
        assert site_analytics.web_vitals_population() == (2 if expected else 1)


def test_observe_only_export_names_population_1(app, db, seeded_data, store, monkeypatch):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    app.config["WEB_VITALS_EXCLUDE_AUTOMATED"] = "false"
    _record(app, _beacon("TTFB", 300, auto="wd"))
    with app.app_context():
        payload = web_vitals_report.export(days=7, now=datetime(2026, 12, 11, 12, 30))
    assert payload["population"] == 1
    assert payload["population_markers"] == [{"population": 1, "first_date": "2026-12-11"}]


def test_the_redis_fallback_keeps_automation_counters_and_the_population(app, db, seeded_data):
    web_vitals_dedupe.set_store_for_tests(None)
    try:
        assert _record(app, _beacon("CLS", 0.05, auto="nd"))
    finally:
        web_vitals_dedupe.set_store_for_tests(None)
    doc = _doc(db, "CLS")
    assert doc["count"] == 1 and doc["defs"] == {"v1": 1}
    assert doc["quality"] == {"dedupe_unavailable": 1, "automation_nd": 1}
    assert doc["pop"] == {"v2": 1}


def test_a_weak_signal_above_the_ceiling_is_still_counted(app, db, seeded_data, store):
    assert not _record(app, _beacon("LCP", 700_000, auto="nd"))
    assert _quality(db, "LCP") == {"over_ceiling": 1, "automation_nd": 1}


def test_windows_before_the_population_marker_are_flagged(app, db, seeded_data, store, monkeypatch):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    app.config["WEB_VITALS_EXCLUDE_AUTOMATED"] = False
    _record(app, _beacon("TTFB", 300, nonce=OTHER_NONCE), when=NOON - timedelta(days=3))
    app.config["WEB_VITALS_EXCLUDE_AUTOMATED"] = True
    _record(app, _beacon("TTFB", 320))
    with app.app_context():
        report = web_vitals_report.field_report(now=datetime(2026, 12, 11, 12, 30))
    assert report["windows"]["7d"]["segments"]["mobile"]["TTFB"]["crosses_population_marker"] is True
    assert report["windows"]["24h"]["segments"]["mobile"]["TTFB"]["crosses_population_marker"] is False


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


def test_redis_claim_script_caps_new_records_per_hour_when_configured():
    url = _test_redis_url()
    redis = pytest.importorskip("redis") if url else None
    if not url:
        pytest.skip("no disposable Redis (MOSO_TEST_REDIS_URL or TEST_REDIS_HOST)")
    client = redis.Redis.from_url(url)
    redis_store = web_vitals_dedupe.RedisVitalDedupeStore(client, ttl=5, max_new_per_hour=1)
    keys = [web_vitals_dedupe.dedupe_key(nonce, "CLS") for nonce in (NONCE, OTHER_NONCE)]
    counter = web_vitals_dedupe.counter_key()
    client.delete(*keys, counter)
    try:
        assert redis_store.claim(keys[0], 1, "b004", 0.05, {}) == ("new", None)
        assert redis_store.claim(keys[1], 1, "b004", 0.05, {}) == ("full", None)
        assert not client.exists(keys[1])
        assert 0 < client.ttl(counter) <= web_vitals_dedupe.DEDUPE_TTL_SECONDS + 3600
    finally:
        client.delete(*keys, counter)


# --- Review fixes: Redis/MongoDB consistency ---------------------------------


def test_lcp_and_ttfb_are_counted_without_a_dedupe_record(app, db, seeded_data, store):
    assert _record(app, _beacon("LCP", 1800))
    assert _record(app, _beacon("TTFB", 300))
    for metric in ("LCP", "TTFB"):
        assert store.claim(web_vitals_dedupe.dedupe_key(NONCE, metric), 1, "b000", 0, {})[0] == "new"
        assert _doc(db, metric)["defs"] == {"v2": 1}
    # A later beacon of a final metric is not expected: counted, not sampled.
    assert not _record(app, _beacon("LCP", 2500, seq=2))
    assert _doc(db, "LCP")["quality"] == {"replacement_unexpected": 1}
    assert _doc(db, "LCP")["count"] == 1


def test_a_failed_mongodb_write_releases_the_claim(app, db, seeded_data, store, monkeypatch):
    original = site_analytics._record_new_web_vital

    def failing(*args, **kwargs):
        raise RuntimeError("write failed")

    monkeypatch.setattr(site_analytics, "_record_new_web_vital", failing)
    assert not _record(app, _beacon("CLS", 0.05))
    monkeypatch.setattr(site_analytics, "_record_new_web_vital", original)
    # Another visit's sample sits in the same bucket.
    assert _record(app, _beacon("CLS", 0.05, nonce=OTHER_NONCE))
    # The failed visit's replacement must not move that sample.
    assert not _record(app, _beacon("CLS", 0.5, seq=2))
    document = _doc(db, "CLS")
    assert document["histogram"] == {"b004": 1}
    assert document["quality"] == {"replacement_orphaned": 1}


def test_a_failed_replacement_write_releases_the_claim(app, db, seeded_data, store, monkeypatch):
    assert _record(app, _beacon("CLS", 0.05))

    def failing(*args, **kwargs):
        raise RuntimeError("write failed")

    monkeypatch.setattr(site_analytics, "_replace_web_vital", failing)
    assert not _record(app, _beacon("CLS", 0.3, seq=2))
    assert store.claim(web_vitals_dedupe.dedupe_key(NONCE, "CLS"), 3, "b029", 0.3, {})[0] == "orphan"


def test_an_unmatched_replacement_releases_the_claim_and_guards_every_marginal(
    app, db, seeded_data, store
):
    assert _record(app, _beacon("CLS", 0.05, nav="navigate", ect="4g"))
    # The histogram still holds the sample, but a marginal lost it.
    db[site_analytics.WEB_VITALS_COLLECTION].update_one(
        {"metric": "CLS"}, {"$set": {"by.nav.navigate.b004": 0}}
    )
    assert not _record(app, _beacon("CLS", 0.5, seq=2))
    document = _doc(db, "CLS")
    assert document["histogram"] == {"b004": 1}
    assert document["by"]["nav"]["navigate"] == {"b004": 0}
    assert document["by"]["ect"]["4g"] == {"b004": 1}
    assert document["quality"] == {"replacement_unmatched": 1}
    # Later beacons of that visit are orphaned, not applied on top.
    assert not _record(app, _beacon("CLS", 0.6, seq=3))
    assert _doc(db, "CLS")["quality"] == {"replacement_unmatched": 1, "replacement_orphaned": 1}


def test_a_full_dedupe_store_falls_back_to_definition_1(app, db, seeded_data, store):
    web_vitals_dedupe.set_store_for_tests(
        web_vitals_dedupe.InMemoryVitalDedupeStore(max_new_per_hour=1)
    )
    assert _record(app, _beacon("CLS", 0.05))
    assert _record(app, _beacon("CLS", 0.05, nonce=OTHER_NONCE))
    document = _doc(db, "CLS")
    assert document["count"] == 2
    assert document["defs"] == {"v2": 1, "v1": 1}
    assert document["quality"] == {"dedupe_full": 1}


def test_release_seen_is_kept_to_the_hour(app, db, seeded_data, store):
    _record(app, _beacon("TTFB", 300))
    seen = _doc(db, "TTFB")["release_seen"][BUILD_SHA[:12]]
    assert (seen.minute, seen.second, seen.microsecond) == (0, 0, 0)


def test_admin_readers_use_definition_2_for_cls_and_flag_overflow(app, db, seeded_data, store, monkeypatch):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    for index in range(12):
        _record(app, {"metric": "CLS", "value": 0.02})  # definition 1
    for index in range(10):
        _record(app, _beacon("CLS", 0.3, nonce=f"{index:032x}"))
    for index in range(10):
        _record(app, {"metric": "LCP", "value": 120000})  # above the top bucket
    with app.app_context():
        summary = {row["metric"]: row for row in site_analytics.get_web_vitals_summary(days=7)}
        explorer = site_analytics.get_web_vitals_explorer(days=7, metric="CLS")
    cls = summary["CLS"]
    assert (cls["count"], cls["excluded"], cls["p50"], cls["average"]) == (10, 12, 0.3, None)
    lcp = summary["LCP"]
    assert lcp["p50"] == 60000 and lcp["p50_overflow"] is True and lcp["p99_overflow"] is True
    site = explorer["rows"][0]
    assert (site["count"], site["excluded"], site["p50"], site["average"]) == (10, 12, 0.3, None)
    # Days that mix definitions show no daily CLS mean.
    assert explorer["series"][""]["values"][-1] is None



def test_withheld_mean_is_explained_to_screen_readers(app, admin_client, db, seeded_data, store, monkeypatch):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    for index in range(12):
        _record(app, {"metric": "CLS", "value": 0.02})  # definition 1
    for index in range(10):
        _record(app, _beacon("CLS", 0.3, nonce=f"{index:032x}"))
    response = admin_client.get("/admin/analytics/?range=7&vitals_metric=CLS")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    reason = "Keskiarvoa ei näytetä, koska osa aikavälin otoksista on kerätty vanhalla mittaustavalla."
    assert f'aria-hidden="true">-</span><span class="visually-hidden">{reason}</span>' in html
    assert "Vanhoja otoksia jätetty pois:\u00a012" in html
    assert "Keskiarvo näkyy viivana, jos osa aikavälin CLS- tai INP-otoksista" in html

def test_negative_cells_are_counted_not_hidden(app, db, seeded_data, store, monkeypatch):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    _record(app, _beacon("CLS", 0.05, nav="navigate"))
    db[site_analytics.WEB_VITALS_COLLECTION].update_one(
        {"metric": "CLS"}, {"$set": {"by.nav.navigate.b004": -1, "histogram.b009": -2}}
    )
    quality = web_vitals_report.data_quality(days=7)
    assert quality["totals"]["negative_buckets"] == 2
    assert web_vitals_report.summarize("CLS", {"b004": 1, "b009": -2})["negative_buckets"] == 1


def test_ttfb_windows_spanning_the_definition_marker_are_flagged(
    app, db, seeded_data, store, monkeypatch
):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    _record(app, {"metric": "TTFB", "value": 300}, when=NOON - timedelta(days=3))  # definition 1
    _record(app, _beacon("TTFB", 320))
    with app.app_context():
        report = web_vitals_report.field_report(now=datetime(2026, 12, 11, 12, 30))
    assert report["windows"]["7d"]["segments"]["mobile"]["TTFB"]["crosses_definition_marker"] is True
    assert report["windows"]["24h"]["segments"]["mobile"]["TTFB"]["crosses_definition_marker"] is False
    assert "crosses_definition_marker" not in report["windows"]["7d"]["segments"]["mobile"]["CLS"]


def test_export_leaves_out_fields_that_could_single_out_a_visit(
    app, db, seeded_data, store, monkeypatch
):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    _record(app, _beacon("TTFB", 300, parts={"dns": 12}))
    for index in range(5):
        _record(app, _beacon("LCP", 1800, nonce=f"{index:032x}"))
    with app.app_context():
        rows = {row["metric"]: row for row in web_vitals_report.export(
            days=7, now=datetime(2026, 12, 11, 12, 30))["vitals"]}
    small = rows["TTFB"]
    assert small["small_cell"] is True
    assert not {"min", "max", "parts", "release_seen"} & set(small)
    assert set(small["by"]) == {"def", "nav", "ect"}
    assert small["histogram"] == {"b005": 1}
    assert "small_cell" not in rows["LCP"] and "hour" in rows["LCP"]["by"]


# --- LCP sub-parts and element classes ---------------------------------------

_LCP_PARTS = {"ttfb": 400, "load_delay": 500, "load_duration": 600, "render_delay": 500}


def test_lcp_parts_and_classes_are_stored_as_bucketed_histograms(app, db, seeded_data, store):
    assert _record(app, _beacon("LCP", 2000, parts=_LCP_PARTS, lh="cdn2", lc="network"))
    doc = _doc(db, "LCP")
    bucket = next(iter(doc["histogram"]))
    assert doc["by"]["lh"] == {"cdn2": {bucket: 1}}
    assert doc["by"]["lc"] == {"network": {bucket: 1}}
    assert set(doc["parts"]) == set(site_analytics.WEB_VITAL_LCP_PARTS)
    for histogram in doc["parts"].values():
        assert sum(histogram.values()) == 1
        assert all(key.startswith("b") for key in histogram)


def test_lcp_classes_need_parts_and_unknown_values_are_bounded(app, db, seeded_data, store):
    # Without parts (an older page or no navigation entry) no class marginal.
    assert _record(app, _beacon("LCP", 1800, lh="cdn2", lc="hit"))
    assert "lh" not in _doc(db, "LCP")["by"]
    assert _record(app, _beacon("LCP", 1800, nonce=OTHER_NONCE, parts=_LCP_PARTS,
                                lh="https://cdn2.mielenosoitukset.fi/x.jpg", lc=None))
    doc = _doc(db, "LCP")
    # An invalid host class is "unknown", never the real "other" class.
    assert set(doc["by"]["lh"]) == {"unknown"}
    assert set(doc["by"]["lc"]) == {"unknown"}
    assert "https" not in repr(doc)


def test_missing_lcp_classes_next_to_parts_are_unknown(app, db, seeded_data, store):
    assert _record(app, _beacon("LCP", 1800, parts=_LCP_PARTS))
    assert _record(app, _beacon("LCP", 1800, nonce=OTHER_NONCE, parts=_LCP_PARTS, lh="", lc=""))
    doc = _doc(db, "LCP")
    assert set(doc["by"]["lh"]) == {"unknown"}
    assert set(doc["by"]["lc"]) == {"unknown"}
    assert sum(doc["by"]["lh"]["unknown"].values()) == 2


def test_part_names_belong_to_their_metric(app, db, seeded_data, store):
    _record(app, _beacon("LCP", 2000, parts={"dns": 10, "ttfb": 400}, lh="self", lc="hit"))
    _record(app, _beacon("TTFB", 300, parts={"dns": 10, "ttfb": 400}))
    assert set(_doc(db, "LCP")["parts"]) == {"ttfb"}
    assert set(_doc(db, "TTFB")["parts"]) == {"dns"}


def test_export_small_cells_leave_out_the_lcp_classes(app, db, seeded_data, store, monkeypatch):
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    _record(app, _beacon("LCP", 2000, parts=_LCP_PARTS, lh="cdn2", lc="network"))
    with app.app_context():
        data = web_vitals_report.export(days=7, now=datetime(2026, 12, 11, 12, 30))
    (row,) = data["vitals"]
    assert row["small_cell"] is True
    assert not {"lh", "lc"} & set(row["by"])
    # The export names the LCP parts and every class value it can hold.
    assert data["dimensions"]["lcp_parts"] == list(site_analytics.WEB_VITAL_LCP_PARTS)
    assert data["dimensions"]["lcp_host"][-1] == data["dimensions"]["lcp_cache"][-1] == "unknown"
    assert data["part_boundaries"] == {"TTFB": "ttfb_parts", "LCP": "ttfb_parts"}
    assert "parts" not in row


@pytest.mark.parametrize("user_agent,expected", [
    ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 Chrome/124 Mobile Safari/537.36", "mobile"),
    ("Mozilla/5.0 (Mobile; rv:120.0; Android) Gecko/120.0 Firefox/120.0", "mobile"),
    ("Mozilla/5.0 (Linux; Android 13; SM-X710) AppleWebKit/537.36 Chrome/124 Safari/537.36", "tablet"),
    ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124 Safari/537.36", "desktop"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) Mobile/15E148", "mobile"),
])
def test_device_classification_is_unchanged_without_the_quadratic_regex(user_agent, expected):
    assert site_analytics.classify_device(user_agent) == expected


def test_device_classification_stays_fast_on_a_hostile_user_agent():
    import time

    started = time.perf_counter()
    assert site_analytics.classify_device("android" * 20000) == "other"
    assert time.perf_counter() - started < 0.5


def test_bfcache_restore_ttfb_is_counted_not_stored_as_a_sample(app, db, seeded_data, store, monkeypatch):
    # A page load and its bfcache restore: the restore is a new visit (new
    # nonce, seq 1) and web-vitals reports its TTFB as 0.
    monkeypatch.setattr(site_analytics, "_helsinki_today", lambda: datetime(2026, 12, 11, 12, 30))
    for index in range(10):
        assert _record(app, _beacon("TTFB", 300, nonce=f"{index:032x}", nav="navigate"))
    for index in range(5):
        assert _record(app, _beacon("TTFB", 0, nonce=f"{index + 100:032x}", nav="back-forward-cache"))
    document = _doc(db, "TTFB")
    assert document["count"] == 10
    assert set(document["histogram"]) == {"b005"}
    assert set(document["by"]["nav"]) == {"navigate"}
    assert document["quality"] == {"bfcache_restore": 5}
    with app.app_context():
        summary = {row["metric"]: row for row in site_analytics.get_web_vitals_summary(days=7)}
        explorer = site_analytics.get_web_vitals_explorer(days=7, metric="TTFB")
        report = web_vitals_report.field_report(now=datetime(2026, 12, 11, 12, 30))
        quality = web_vitals_report.data_quality(days=7, now=datetime(2026, 12, 11, 12, 30))
    # Headline TTFB: the ten page loads only.
    assert (summary["TTFB"]["count"], summary["TTFB"]["p50"]) == (10, 300)
    assert (explorer["rows"][0]["count"], explorer["rows"][0]["p50"]) == (10, 300)
    for window in ("24h", "7d", "28d"):
        assert report["windows"][window]["segments"]["mobile"]["TTFB"]["n"] == 10
    # Restores stay visible as their own count.
    assert quality["totals"]["bfcache_restore"] == 5
    (row,) = [row for row in quality["rows"] if row["samples"]["TTFB"]]
    assert row["samples"]["TTFB"] == 10 and row["quality"]["bfcache_restore"] == 5


def test_bfcache_restore_rules_follow_the_other_ttfb_beacons(app, db, seeded_data, store):
    # TTFB is not replaceable: a later sequence number is still unexpected.
    assert not _record(app, _beacon("TTFB", 0, seq=2, nav="back-forward-cache"))
    # A browser without crypto.getRandomValues (no nonce) is counted the same way.
    assert _record(app, {"metric": "TTFB", "value": 0, "nav": "back-forward-cache"})
    document = _doc(db, "TTFB")
    assert document["quality"] == {"replacement_unexpected": 1, "bfcache_restore": 1}
    assert "count" not in document and "histogram" not in document
