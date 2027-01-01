"""Date rules for public demonstration search discovery."""

from datetime import date, datetime, timedelta

from mielenosoitukset_fi.utils.demo_seo import (
    demo_date_is_in_sitemap_window,
    demo_is_beyond_future_horizon,
    demo_sitemap_priority,
    parse_demo_date,
    sitemap_date_window,
)


REFERENCE_DATE = date(2026, 6, 15)
WINDOW_START = date(2025, 6, 15)
WINDOW_END = date(2028, 6, 14)


def test_parse_demo_date_reads_dates_datetimes_and_iso_strings():
    for value in (
        date(2026, 6, 15),
        datetime(2026, 6, 15, 18, 30),
        "  2026-06-15  ",
    ):
        parsed = parse_demo_date(value)
        assert type(parsed) is date
        assert parsed == date(2026, 6, 15)


def test_parse_demo_date_returns_none_for_unreadable_values():
    for value in ("not a date", None, 20260615):
        assert parse_demo_date(value) is None


def test_sitemap_date_window_around_reference_date():
    assert sitemap_date_window(REFERENCE_DATE) == (WINDOW_START, WINDOW_END)


def test_sitemap_window_includes_both_ends_only():
    for value, expected in (
        (WINDOW_START, True),
        (WINDOW_END, True),
        (WINDOW_START - timedelta(days=1), False),
        (WINDOW_END + timedelta(days=1), False),
        ("not a date", False),
    ):
        assert demo_date_is_in_sitemap_window(value, REFERENCE_DATE) is expected


def test_only_later_or_unreadable_dates_are_beyond_future_horizon():
    for value, expected in (
        (date(2028, 6, 14), False),
        (date(2028, 6, 15), True),
        ("not a date", True),
        (date(2020, 1, 1), False),
    ):
        assert demo_is_beyond_future_horizon(value, REFERENCE_DATE) is expected


def test_sitemap_priority_on_reference_date_far_future_and_unreadable():
    assert demo_sitemap_priority(REFERENCE_DATE, REFERENCE_DATE) == "1"
    for days in (730, 731, 3650):
        value = REFERENCE_DATE + timedelta(days=days)
        assert demo_sitemap_priority(value, REFERENCE_DATE) == "0.5"
    assert demo_sitemap_priority("not a date", REFERENCE_DATE) == "0.5"


def test_sitemap_priority_is_symmetric_and_never_rises_with_distance():
    previous = 1.0
    for days in range(801):
        offset = timedelta(days=days)
        after = demo_sitemap_priority(REFERENCE_DATE + offset, REFERENCE_DATE)
        before = demo_sitemap_priority(REFERENCE_DATE - offset, REFERENCE_DATE)
        assert before == after
        assert float(after) <= previous
        previous = float(after)
