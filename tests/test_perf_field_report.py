"""Keep scripts/perf/field_report.py in step with the server's Web Vitals buckets."""

import importlib.util
from pathlib import Path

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
