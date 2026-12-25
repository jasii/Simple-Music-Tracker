"""Release dates as MusicBrainz gives them: '2027', '2027-03' or '2027-03-14'.

A partial date means "some time in that month or year", so nothing is out until
the whole period has passed.
"""

import calendar
import re
from datetime import date

_PATTERN = re.compile(r"(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?")


def parse(value):
    """(first possible date, 'day' | 'month' | 'year'), or (None, None)."""
    match = _PATTERN.fullmatch(str(value or "").strip())
    if not match:
        return None, None
    year, month, day = match.groups()
    precision = "day" if day else "month" if month else "year"
    try:
        return date(int(year), int(month or 1), int(day or 1)), precision
    except ValueError:
        return None, None


def earliest(value):
    return parse(value)[0]


def latest(value):
    """The last day the release could come out, or None."""
    first, precision = parse(value)
    if precision == "year":
        return date(first.year, 12, 31)
    if precision == "month":
        return date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])
    return first


def is_out(value, today):
    last = latest(value)
    return last is not None and last <= today


def label(value):
    """'14 March 2027', 'March 2027' or '2027'; None without a usable date."""
    first, precision = parse(value)
    if precision is None:
        return None
    if precision == "year":
        return str(first.year)
    month = f"{calendar.month_name[first.month]} {first.year}"
    return month if precision == "month" else f"{first.day} {month}"
