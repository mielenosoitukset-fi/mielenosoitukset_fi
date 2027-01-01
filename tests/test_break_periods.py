"""Tests for grouping break days; runnable with only the standard library."""

import importlib.util
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

# Load the file directly so that no project package has to be importable.
_MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "mielenosoitukset_fi"
    / "utils"
    / "break_periods.py"
)
_SPEC = importlib.util.spec_from_file_location("break_periods", _MODULE_PATH)
break_periods = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(break_periods)
group_break_dates = break_periods.group_break_dates


def _days(first, count):
    start = date.fromisoformat(first)
    return [(start + timedelta(days=offset)).isoformat() for offset in range(count)]


def _expand(periods):
    expanded = []
    for start, end in periods:
        length = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
        expanded.extend(_days(start, length))
    return expanded


class GroupBreakDatesTests(unittest.TestCase):
    def test_no_days(self):
        self.assertEqual(group_break_dates([]), [])
        self.assertEqual(group_break_dates(None), [])

    def test_run_becomes_one_period(self):
        self.assertEqual(
            group_break_dates(_days("2099-07-01", 30)),
            [("2099-07-01", "2099-07-30")],
        )

    def test_single_day_stays_single(self):
        self.assertEqual(
            group_break_dates(["2099-07-01"]), [("2099-07-01", "2099-07-01")]
        )

    def test_two_runs_stay_apart(self):
        self.assertEqual(
            group_break_dates(
                ["2099-07-01", "2099-07-02", "2099-07-04", "2099-07-05"]
            ),
            [("2099-07-01", "2099-07-02"), ("2099-07-04", "2099-07-05")],
        )

    def test_run_crosses_month_and_year_boundaries(self):
        self.assertEqual(
            group_break_dates(_days("2099-11-30", 34)),
            [("2099-11-30", "2100-01-02")],
        )

    def test_run_of_367_days_is_split_at_the_range_limit(self):
        days = _days("2099-01-01", 367)
        periods = group_break_dates(days)
        self.assertEqual(
            periods, [(days[0], days[365]), (days[366], days[366])]
        )
        self.assertEqual(_expand(periods), days)

    def test_repeated_and_unordered_days(self):
        self.assertEqual(
            group_break_dates(
                ["2099-07-03", "2099-07-01", "2099-07-02", "2099-07-01"]
            ),
            [("2099-07-01", "2099-07-03")],
        )

    def test_expanding_periods_gives_the_same_days(self):
        days = _days("2099-01-01", 780) + _days("2101-06-01", 19) + ["2102-01-01"]
        self.assertEqual(len(days), 800)
        periods = group_break_dates(list(reversed(days)))
        self.assertEqual(_expand(periods), days)
        for start, end in periods:
            length = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
            self.assertLessEqual(length, break_periods.MAX_RANGE_DAYS)

    def test_stored_date_objects_count_as_their_day(self):
        self.assertEqual(
            group_break_dates(
                [date(2099, 7, 1), datetime(2099, 7, 2, 12, 30), "2099-7-3"]
            ),
            [("2099-07-01", "2099-07-03")],
        )

    def test_values_that_are_not_dates_are_kept_as_single_periods(self):
        self.assertEqual(
            group_break_dates(["later", "2099-07-01", "2099-02-30", "2099-07-02"]),
            [
                ("2099-07-01", "2099-07-02"),
                ("later", "later"),
                ("2099-02-30", "2099-02-30"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
