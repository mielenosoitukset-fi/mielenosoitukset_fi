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


# --- Measurement definition 2: overflow bucket and definition selection -------

# sha256 of build_baseline(<_FIXTURE export>, "2026-12-11T11:10Z") as produced
# before definition-2 support. A definition-1 export must keep giving these
# exact bytes, so existing baselines stay reproducible.
_LEGACY_BASELINE_SHA256 = "984b175accab259ca1551ec2fe7a77495d8f5d6a6be36a1522777cb2f44a3e6c"


def test_definition_1_baseline_bytes_are_unchanged(tmp_path):
    report = _load()
    baseline = report.build_baseline(str(_write_fixture(tmp_path)), "2026-12-11T11:10Z")
    assert hashlib.sha256(baseline.encode()).hexdigest() == _LEGACY_BASELINE_SHA256


def _export(tmp_path, docs, **extra):
    path = tmp_path / "export2.json"
    path.write_text(json.dumps({"vitals": docs, **extra}))
    return path


def test_overflow_percentiles_are_flagged_not_clipped(tmp_path):
    report = _load()
    top = f"b{len(report.MS):03d}"
    # 96 samples at <= 1000 ms and 4 above 60 000 ms: p95 is inside the
    # buckets, p99 lands in the overflow bucket.
    docs = [_doc("2026-12-11", "mobile", "LCP", 100, 96 * 900.0 + 4 * 70000.0, {"b019": 96, top: 4})]
    result = report.main(str(_export(tmp_path, docs)), 7, [])
    lcp = result["groups"]["all"]["LCP"]
    assert lcp["p95"] == 1000
    assert lcp["p99"] is None and lcp["p99_above"] == 60000
    assert lcp["overflow_n"] == 4
    assert "p95_above" not in lcp
    # A short histogram without an overflow bucket keeps the server's
    # top-bound fall-through rather than inventing an overflow.
    assert report.quantile({"b000": 1}, 2, report.MS, 0.99) == (report.MS[-1], None)


def test_cls_and_inp_use_definition_2_samples_when_the_export_has_them(tmp_path):
    report = _load()
    cls_doc = _doc("2026-12-11", "mobile", "CLS", 10, 1.0, {"b000": 6, "b009": 4})
    cls_doc["by"] = {"def": {"v1": {"b000": 6}, "v2": {"b009": 4}}}
    lcp_doc = _doc("2026-12-11", "mobile", "LCP", 2, 2000.0, {"b019": 2})
    lcp_doc["by"] = {"def": {"v2": {"b019": 2}}}
    result = report.main(str(_export(tmp_path, [cls_doc, lcp_doc])), 7, [])
    cls = result["groups"]["all"]["CLS"]
    assert cls["n"] == 4 and cls["definition"] == 2 and cls["excluded_older"] == 6
    assert cls["p50"] == 0.1
    assert "mean" not in cls  # the stored sum also covers the excluded samples
    lcp = result["groups"]["all"]["LCP"]
    assert lcp["n"] == 2 and lcp["mean"] == 1000.0 and "definition" not in lcp


def test_mismatched_export_boundaries_fail_clearly(tmp_path):
    report = _load()
    docs = [_doc("2026-12-11", "mobile", "LCP", 1, 100.0, {"b001": 1})]
    path = _export(tmp_path, docs, boundaries={"ms": [100, 200], "cls": report.CLS})
    with pytest.raises(SystemExit, match="boundaries differ"):
        report.main(str(path), 7, [])
    same = _export(tmp_path, docs, boundaries={"ms": report.MS, "cls": report.CLS})
    assert report.main(str(same), 7, [])["groups"]["all"]["LCP"]["n"] == 1


def test_text_output_marks_overflow(tmp_path):
    import subprocess
    import sys

    top = "b123"
    docs = [_doc("2026-12-11", "mobile", "LCP", 2, 140000.0, {top: 2})]
    path = _export(tmp_path, docs)
    output = subprocess.run([sys.executable, str(_SCRIPT), str(path), "7"],
                            capture_output=True, text=True, check=True).stdout
    assert "p50=>60000" in output.replace(" ", "")


def test_groups_with_only_older_cls_samples_keep_a_row(tmp_path):
    """A group with no definition-2 CLS yet reports n 0 and the excluded
    count, not nothing, so it cannot be mistaken for a group without traffic."""
    import subprocess
    import sys

    report = _load()
    desktop = _doc("2026-12-11", "desktop", "CLS", 10, 0.5, {"b004": 10})
    desktop["by"] = {"def": {"v2": {"b004": 10}}}
    mobile = _doc("2026-12-11", "mobile", "CLS", 900, 45.0, {"b004": 900})
    path = _export(tmp_path, [desktop, mobile])
    result = report.main(str(path), 7, ["device"])
    assert result["groups"]["mobile"]["CLS"] == {
        "n": 0, "definition": 2, "excluded_older": 900,
        "p50": None, "p75": None, "p90": None, "p95": None, "p99": None,
    }
    assert result["groups"]["desktop"]["CLS"]["n"] == 10
    output = subprocess.run([sys.executable, str(_SCRIPT), str(path), "7", "device"],
                            capture_output=True, text=True, check=True).stdout
    mobile_line = next(line for line in output.splitlines() if line.startswith("mobile"))
    assert "n=     0" in mobile_line and "p50=     -" in mobile_line
    assert "excluded_older=900" in mobile_line


def test_overflow_is_flagged_only_for_ranks_inside_the_overflow_bucket():
    report = _load()
    # count exceeds the histogram total: ranks past the recorded samples fall
    # through to the top bound as before; only a rank inside b123 is overflow.
    histogram = {"b000": 50, "b123": 1}
    assert report.quantile(histogram, 51, report.MS, 0.99) == (None, 60000)
    assert report.quantile(histogram, 51, report.MS, 0.95) == (50, None)
    assert report.quantile(histogram, 100, report.MS, 0.95) == (report.MS[-1], None)


def test_bucket_keys_outside_the_table_are_ignored_for_definition_2(tmp_path):
    report = _load()
    doc = _doc("2026-12-11", "mobile", "CLS", 6, 0.1, {"b000": 1, "b999": 5})
    doc["by"] = {"def": {"v2": {"b000": 1, "b999": 5}}}
    cls = report.main(str(_export(tmp_path, [doc])), 7, [])["groups"]["all"]["CLS"]
    assert cls["n"] == 1 and cls["p50"] == 0.01 and cls["excluded_older"] == 5


def test_non_object_boundaries_fail_clearly(tmp_path):
    report = _load()
    docs = [_doc("2026-12-11", "mobile", "LCP", 1, 100.0, {"b001": 1})]
    with pytest.raises(SystemExit, match="not an object"):
        report.main(str(_export(tmp_path, docs, boundaries=[1, 2])), 7, [])


def test_mean_only_when_every_stored_sample_is_counted(tmp_path):
    report = _load()
    doc = _doc("2026-12-11", "mobile", "INP", 0, 0.0, {})
    doc["by"] = {"def": {"v2": {"b001": 3}}}
    inp = report.main(str(_export(tmp_path, [doc])), 7, [])["groups"]["all"]["INP"]
    assert inp["n"] == 3 and "mean" not in inp


def _audit(when, old, new, result=True, name="security_level"):
    # The shape of a Cloudflare account audit-log entry (actor fields left out).
    # The times in these tests are made up.
    return {"action": {"result": result, "type": "change_setting"},
            "metadata": {"name": name, "old_value": old, "value": new, "type": "firewall",
                         "zone_name": "mielenosoitukset.fi"},
            "resource": {"type": "zone"}, "when": when}


def test_audit_log_security_level_changes_become_challenge_intervals(tmp_path):
    report = _load()
    path = tmp_path / "audit.json"
    path.write_text(json.dumps({"result": [
        _audit("2026-01-15T10:30:00Z", "under_attack", "med"),
        _audit("2026-01-15T09:00:00Z", "med", "under_attack"),
        _audit("2026-01-14T22:40:00Z", "med", "under_attack"),
        _audit("2026-01-14T23:10:00Z", "under_attack", "high"),
        _audit("2026-01-15T13:00:00Z", "med", "under_attack", result=False),
        _audit("2026-01-15T13:30:00Z", "off", "on", name="always_use_https"),
        _audit("2026-01-15T14:00:00Z", "med", "under_attack"),
    ]}))
    intervals = report.load_mitigations(str(path))
    utc = report.datetime.timezone.utc
    at = lambda text: report.datetime.datetime.fromisoformat(text).replace(tzinfo=utc)
    assert intervals == [
        (at("2026-01-14T22:40:00"), at("2026-01-14T23:10:00"), "under_attack"),
        (at("2026-01-15T09:00:00"), at("2026-01-15T10:30:00"), "under_attack"),
        (at("2026-01-15T14:00:00"), None, "under_attack"),
    ]


def test_an_export_that_starts_in_challenge_mode_opens_the_first_interval(tmp_path):
    report = _load()
    path = tmp_path / "audit.json"
    path.write_text(json.dumps([_audit("2026-01-15T05:00:00Z", "under_attack", "med")]))
    (interval,) = report.load_mitigations(str(path))
    assert interval[0] is None and interval[2] == "under_attack"


def test_overlay_splits_hours_by_helsinki_date(tmp_path):
    report = _load()
    path = tmp_path / "intervals.json"
    # 21:30Z on 14 Jan is 23:30 in Helsinki: half an hour on the 14th, the
    # rest on the 15th.
    path.write_text(json.dumps({"intervals": [
        {"start": "2026-01-14T21:30:00Z", "end": "2026-01-15T01:00:00Z"},
        {"start": "2025-12-06T00:00:00Z", "end": "2025-12-07T00:00:00Z"},
    ]}))
    result = report.main(str(_export(tmp_path, [_doc("2026-01-15", "mobile", "LCP", 1, 900.0, {"b017": 1})])),
                         7, [], mitigations=str(path))
    assert result["mitigations"] == {
        "intervals": [{"start": "2026-01-14T21:30:00Z", "end": "2026-01-15T01:00:00Z",
                       "mode": "under_attack"}],
        "hours_by_date": {"2026-01-14": 0.5, "2026-01-15": 3.0},
    }


def test_open_interval_is_clipped_to_the_window_end(tmp_path):
    report = _load()
    path = tmp_path / "intervals.json"
    path.write_text(json.dumps({"intervals": [{"start": "2026-01-15T20:00:00Z", "end": None}]}))
    result = report.main(str(_export(tmp_path, [_doc("2026-01-15", "mobile", "LCP", 1, 900.0, {"b017": 1})])),
                         7, [], mitigations=str(path))
    assert result["mitigations"]["hours_by_date"] == {"2026-01-15": 2.0}
    assert result["mitigations"]["intervals"][0]["end"] is None


def test_bad_mitigation_files_fail_clearly(tmp_path):
    report = _load()
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"something": 1}))
    with pytest.raises(SystemExit, match="neither an intervals file"):
        report.load_mitigations(str(path))
    path.write_text(json.dumps({"intervals": [{"start": "2026-01-15T10:00:00Z", "end": "2026-01-15T09:00:00Z"}]}))
    with pytest.raises(SystemExit, match="ends before it starts"):
        report.load_mitigations(str(path))
    path.write_text(json.dumps({"intervals": [{"start": "2026-01-15T10:00:00", "end": None}]}))
    with pytest.raises(SystemExit, match="without a time zone"):
        report.load_mitigations(str(path))


def test_text_output_lists_challenge_hours_and_json_flag_is_not_a_group(tmp_path):
    import subprocess
    import sys

    path = _export(tmp_path, [_doc("2026-01-15", "mobile", "LCP", 1, 900.0, {"b017": 1})])
    intervals = tmp_path / "intervals.json"
    intervals.write_text(json.dumps({"intervals": [
        {"start": "2026-01-15T09:00:00Z", "end": "2026-01-15T10:30:00Z"}]}))
    text = subprocess.run([sys.executable, str(_SCRIPT), str(path), "7", "--mitigations", str(intervals)],
                          capture_output=True, text=True, check=True).stdout
    assert "challenge periods: 2026-01-15 1.5 h" in text
    plain = subprocess.run([sys.executable, str(_SCRIPT), str(path), "7"],
                           capture_output=True, text=True, check=True).stdout
    assert "challenge periods" not in plain
    data = json.loads(subprocess.run([sys.executable, str(_SCRIPT), str(path), "7", "--json"],
                                     capture_output=True, text=True, check=True).stdout)
    assert data["group_by"] == [] and "all" in data["groups"]


def test_bfcache_restores_are_reported_beside_ttfb_not_in_it(tmp_path):
    import subprocess
    import sys

    restored = _doc("2026-12-11", "mobile", "TTFB", 2, 600.0, {"b005": 2})
    restored["quality"] = {"bfcache_restore": 3}
    path = _export(tmp_path, [restored, _doc("2026-12-11", "mobile", "LCP", 1, 900.0, {"b017": 1})])
    report = _load().main(str(path), 7, ["device"])
    ttfb = report["groups"]["mobile"]["TTFB"]
    assert (ttfb["n"], ttfb["p50"], ttfb["bfcache_restores"]) == (2, 300, 3)
    assert "bfcache_restores" not in report["groups"]["mobile"]["LCP"]
    output = subprocess.run([sys.executable, str(_SCRIPT), str(path), "7"],
                            capture_output=True, text=True, check=True).stdout
    assert "bfcache_restores=3 (not in TTFB)" in output


@pytest.mark.parametrize("export_date, interval, hours", [
    # Clocks go back on 25 October 2026: that Helsinki date has 25 hours.
    ("2026-10-26", ("2026-10-24T12:00:00Z", "2026-10-26T12:00:00Z"),
     {"2026-10-24": 9.0, "2026-10-25": 25.0, "2026-10-26": 14.0}),
    # Clocks go forward on 29 March 2026: that Helsinki date has 23 hours.
    ("2026-03-30", ("2026-03-28T12:00:00Z", "2026-03-30T12:00:00Z"),
     {"2026-03-28": 10.0, "2026-03-29": 23.0, "2026-03-30": 15.0}),
], ids=["clocks-back", "clocks-forward"])
def test_daylight_saving_days_count_their_real_length(tmp_path, export_date, interval, hours):
    report = _load()
    path = tmp_path / "intervals.json"
    path.write_text(json.dumps({"intervals": [{"start": interval[0], "end": interval[1]}]}))
    result = report.main(str(_export(tmp_path, [_doc(export_date, "mobile", "LCP", 1, 900.0, {"b017": 1})])),
                         7, [], mitigations=str(path))
    assert result["mitigations"]["hours_by_date"] == hours


def test_overlapping_intervals_are_counted_once(tmp_path):
    report = _load()
    path = tmp_path / "intervals.json"
    path.write_text(json.dumps({"intervals": [
        {"start": "2026-01-15T09:00:00Z", "end": "2026-01-15T11:00:00Z"},
        {"start": "2026-01-15T10:00:00Z", "end": "2026-01-15T12:00:00Z"},
        {"start": "2026-01-15T10:30:00Z", "end": "2026-01-15T10:45:00Z"},
    ]}))
    result = report.main(str(_export(tmp_path, [_doc("2026-01-15", "mobile", "LCP", 1, 900.0, {"b017": 1})])),
                         7, [], mitigations=str(path))
    assert result["mitigations"]["hours_by_date"] == {"2026-01-15": 3.0}
    assert len(result["mitigations"]["intervals"]) == 3


def test_zero_length_and_touching_intervals_are_left_out(tmp_path):
    report = _load()
    path = tmp_path / "intervals.json"
    # The window starts at midnight Helsinki time on 9 Jan, 22:00Z on 8 Jan.
    path.write_text(json.dumps({"intervals": [
        {"start": "2026-01-15T09:00:00Z", "end": "2026-01-15T09:00:00Z"},
        {"start": "2026-01-08T20:00:00Z", "end": "2026-01-08T22:00:00Z"},
    ]}))
    result = report.main(str(_export(tmp_path, [_doc("2026-01-15", "mobile", "LCP", 1, 900.0, {"b017": 1})])),
                         7, [], mitigations=str(path))
    assert result["mitigations"] == {"intervals": [], "hours_by_date": {}}


def test_an_interval_from_before_the_window_counts_from_the_window_start(tmp_path):
    report = _load()
    path = tmp_path / "intervals.json"
    # 22:00 to 01:00 Helsinki time across the window's first midnight.
    path.write_text(json.dumps({"intervals": [
        {"start": "2026-01-08T20:00:00Z", "end": "2026-01-08T23:00:00Z"},
    ]}))
    result = report.main(str(_export(tmp_path, [_doc("2026-01-15", "mobile", "LCP", 1, 900.0, {"b017": 1})])),
                         7, [], mitigations=str(path))
    assert result["mitigations"]["hours_by_date"] == {"2026-01-09": 1.0}


def test_other_setting_changes_do_not_end_a_challenge_period(tmp_path):
    report = _load()
    path = tmp_path / "audit.json"
    path.write_text(json.dumps([
        _audit("2026-01-15T09:00:00Z", "med", "under_attack"),
        _audit("2026-01-15T09:30:00Z", "off", "on", name="always_use_https"),
        _audit("2026-01-15T10:30:00Z", "under_attack", "med"),
    ]))
    utc = report.datetime.timezone.utc
    at = lambda text: report.datetime.datetime.fromisoformat(text).replace(tzinfo=utc)
    assert report.load_mitigations(str(path)) == [
        (at("2026-01-15T09:00:00"), at("2026-01-15T10:30:00"), "under_attack"),
    ]


def test_audit_entry_without_a_time_fails_clearly(tmp_path):
    report = _load()
    path = tmp_path / "audit.json"
    entry = _audit("2026-01-15T09:00:00Z", "med", "under_attack")
    del entry["when"]
    path.write_text(json.dumps([entry]))
    with pytest.raises(SystemExit, match="has no time"):
        report.load_mitigations(str(path))
