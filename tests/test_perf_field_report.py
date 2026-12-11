"""Keep scripts/perf/field_report.py in step with the server's Web Vitals buckets."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from mielenosoitukset_fi.utils import site_analytics

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "perf" / "field_report.py"


def _load():
    spec = importlib.util.spec_from_file_location("field_report", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bucket_tables_match_server():
    report = _load()
    assert tuple(report.MS) == site_analytics._WEB_VITAL_MS_BUCKETS
    assert tuple(report.CLS) == site_analytics._WEB_VITAL_CLS_BUCKETS


def test_percentile_matches_server():
    """One sample per bucket makes every rank land on a different bound, so a
    change to the rank rule (ceil, comparison, key format) changes a result."""
    report = _load()
    cases = [
        (report.MS, site_analytics._WEB_VITAL_MS_BUCKETS),
        (report.CLS, site_analytics._WEB_VITAL_CLS_BUCKETS),
    ]
    for script_bounds, server_bounds in cases:
        for count in range(1, 41):
            histogram = {f"b{i:03d}": 1 for i in range(count)}
            for p in (0.5, 0.75, 0.9, 0.95, 0.99):
                assert report.pct(histogram, count, script_bounds, p) == (
                    site_analytics._histogram_percentile(histogram, count, server_bounds, p)
                ), (count, p)


def test_fallthrough_matches_server_when_histogram_is_short():
    """A histogram summing to less than its count returns the top bound on both sides."""
    report = _load()
    histogram = {"b000": 1}
    for p in (0.5, 0.99):
        assert report.pct(histogram, 2, report.MS, p) == site_analytics._histogram_percentile(
            histogram, 2, site_analytics._WEB_VITAL_MS_BUCKETS, p
        )
    assert report.pct(histogram, 2, report.MS, 0.99) == report.MS[-1]


class _Request:
    host = "localhost"
    headers = {
        "Referer": "http://localhost/demonstrations",
        "User-Agent": "Mozilla/5.0 (Linux; Android 13; Mobile) Chrome/124",
    }


def _stored_bucket(monkeypatch, metric, value):
    collection = type("C", (), {})()
    calls = []
    collection.update_one = lambda flt, update, upsert: calls.append(update)
    monkeypatch.setattr(site_analytics, "_web_vitals_collection", lambda: collection)
    assert site_analytics.record_web_vital({"metric": metric, "value": value}, request=_Request())
    (key,) = [k for k in calls[0]["$inc"] if k.startswith("histogram.")]
    return key.split(".", 1)[1]


@pytest.mark.parametrize(
    "metric,value",
    [
        ("LCP", 0.0), ("LCP", 50.0), ("LCP", 50.001), ("LCP", 4999.9), ("LCP", 5000.0),
        ("LCP", 5000.1), ("LCP", 10000.0), ("LCP", 59999.0), ("LCP", 60000.0),
        ("CLS", 0.0), ("CLS", 0.01), ("CLS", 0.0101), ("CLS", 1.0), ("CLS", 1.05), ("CLS", 5.0),
    ],
)
def test_server_bucket_assignment_matches_report_upper_bounds(monkeypatch, metric, value):
    """The server stores a value in the bucket whose bound the report prints:
    the bound is >= the value and the previous bound is < the value."""
    report = _load()
    bounds = report.CLS if metric == "CLS" else report.MS
    key = _stored_bucket(monkeypatch, metric, value)
    index = int(key[1:])
    assert key == f"b{index:03d}"
    assert bounds[index] >= value
    assert index == 0 or bounds[index - 1] < value
    assert report.pct({key: 1}, 1, bounds, 0.5) == bounds[index]


def _doc(date, device, metric, count, total, histogram, page_type="demonstrations"):
    return {"date": date, "page_type": page_type, "device": device, "metric": metric,
            "count": count, "sum": total, "histogram": histogram}


_FIXTURE = {"vitals": [
    _doc("2026-12-10", "mobile", "LCP", 3, 3000.0, {"b009": 1, "b019": 1, "b039": 1}),
    _doc("2026-12-11", "mobile", "LCP", 1, 4000.0, {"b079": 1}),
    _doc("2026-12-11", "mobile", "CLS", 4, 0.5, {"b000": 2, "b009": 1, "b039": 1}),
    _doc("2026-12-11", "mobile", "INP", 0, 0.0, {}),
    _doc("2026-12-11", "desktop", "TTFB", 2, 300.0, {"b001": 1, "b003": 1}),
    _doc("2026-11-14", "desktop", "TTFB", 1, 100.0, {"b001": 1}),
    _doc("2026-11-13", "desktop", "TTFB", 1, 5000.0, {"b099": 1}),
    _doc("2026-11-01", "mobile", "LCP", 100, 900000.0, {"b179": 100}),
]}


def _write_fixture(tmp_path):
    path = tmp_path / "export.json"
    path.write_text(json.dumps(_FIXTURE))
    return path


def test_summaries_from_fixture(tmp_path):
    report = _load()
    result = report.main(str(_write_fixture(tmp_path)), 28, ["device"])
    assert result["window"] == ["2026-11-14", "2026-12-11"]
    mobile, desktop = result["groups"]["mobile"], result["groups"]["desktop"]

    assert mobile["LCP"] == {"n": 4, "mean": 1750.0, "p50": 1000, "p75": 2000,
                             "p90": 4000, "p95": 4000, "p99": 4000}
    assert mobile["CLS"] == {"n": 4, "mean": 0.125, "p50": 0.01, "p75": 0.1,
                             "p90": 0.4, "p95": 0.4, "p99": 0.4, "le_first_bucket_share": 0.5}
    assert "INP" not in mobile
    assert desktop["TTFB"] == {"n": 3, "mean": 133.0, "p50": 100, "p75": 200,
                               "p90": 200, "p95": 200, "p99": 200}

    week = report.main(str(_write_fixture(tmp_path)), 7, [])
    assert week["window"] == ["2026-12-05", "2026-12-11"]
    assert week["groups"]["all"]["TTFB"]["n"] == 2


def test_baseline_is_deterministic_and_identifies_its_export(tmp_path):
    report = _load()
    path = _write_fixture(tmp_path)
    first = report.build_baseline(str(path), "2026-12-11T11:10Z")
    assert first == report.build_baseline(str(path), "2026-12-11T11:10Z")
    data = json.loads(first)
    assert data["export_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert set(data["windows"]) == {"28d", "7d"}
    assert data["windows"]["28d"]["by_device"]["mobile"]["LCP"]["n"] == 4
    assert data["windows"]["28d"]["by_page_type_device"]["demonstrations/desktop"]["TTFB"]["n"] == 3


def test_empty_export_fails_clearly(tmp_path):
    report = _load()
    path = tmp_path / "empty.json"
    path.write_text(json.dumps({"vitals": []}))
    with pytest.raises(SystemExit, match="no web_vitals_daily documents"):
        report.main(str(path), 28, [])
