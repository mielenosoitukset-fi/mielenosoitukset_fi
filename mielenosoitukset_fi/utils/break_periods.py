"""Group the saved break days of a recurring series into inclusive periods."""

from datetime import date, datetime

# The longest inclusive range that the edit form accepts in one row.
MAX_RANGE_DAYS = 366


def _as_day(value):
    """Return the day that ``value`` stands for, or ``None`` if it is not a date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def group_break_dates(break_dates):
    """Return ``(start, end)`` periods that cover the given break days.

    Consecutive days form one period of at most ``MAX_RANGE_DAYS`` days, and a
    longer run continues in the next period. A single day has ``start == end``.
    Dates are returned as ISO strings in ascending order, without repeats. A
    value that is not a date follows them unchanged, as a period of its own.
    """
    days = set()
    others = []
    for value in break_dates or []:
        day = _as_day(value)
        if day is None:
            others.append(value)
        else:
            days.add(day)

    periods = []
    for day in sorted(days):
        if periods:
            start, end = periods[-1]
            if (day - end).days == 1 and (day - start).days < MAX_RANGE_DAYS:
                periods[-1] = (start, day)
                continue
        periods.append((day, day))

    return [(start.isoformat(), end.isoformat()) for start, end in periods] + [
        (value, value) for value in others
    ]
