"""Followed artists' releases by date: the rows behind /api/upcoming and the calendar."""

from datetime import date, timedelta

from . import (
    album as album_detail,
    dates,
    db,
    gaps,
)


# --- helpers ----------------------------------------------------------------

WINDOWS = {
    "day": 1,
    "week": 7,
    "next-week": 14,
    "month": 30,
}


def _window_bounds(window):
    """Return (start, end) dates for a named window.

    'next-week' covers days 7-14 from today; the others start today.
    """
    today = date.today()
    if window == "next-week":
        return today + timedelta(days=7), today + timedelta(days=14)
    days = WINDOWS.get(window, 30)
    return today, today + timedelta(days=days)


def _row_to_dict(row):
    out = {k: row[k] for k in row.keys()}
    # Releases: whether it's a live set / compilation / ... (Upcoming hides
    # those unless asked).
    if "secondary_types" in out:
        out["secondary"] = gaps.is_secondary(out["secondary_types"])
    return out


def _dated_item(row, today):
    """The row with its place on the timeline, or None without a usable date.

    A month- or year-only date sits at the end of its period.
    """
    when = dates.latest(row["release_date"])
    if when is None:
        return None
    item = _row_to_dict(row)
    item["normalized_date"] = when.isoformat()
    item["date_precision"] = dates.parse(row["release_date"])[1]
    item["days_until"] = (when - today).days
    return item


_PRECISION_ORDER = {"day": 0, "month": 1, "year": 2}


def _timeline_key(item):
    """Soonest first; on a shared day, exact dates before partial ones."""
    return item["normalized_date"], _PRECISION_ORDER[item["date_precision"]]


def _apply_art_overrides(items):
    """Swap seeded CAA cover URLs for covers the art resolver already found.

    Release rows store an unverified coverartarchive URL that 404s when the
    release-group has no front image; once the resolver has found a real cover
    (Last.fm) it's remembered per release-group, and using it here saves every
    list view from replaying the 404 + resolve dance.
    """
    overrides = album_detail.release_art_overrides(
        [it.get("mbid") for it in items]
    )
    for it in items:
        img = overrides.get(it.get("mbid"))
        if img:
            it["image_url"] = img
    return items


def _query_upcoming(window="month", include_past=False):
    """Return upcoming releases joined with artist info for a window."""
    start, end = _window_bounds(window)
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT r.*, a.name AS artist_name, a.id AS artist_id, "
            "a.subscription AS subscription "
            "FROM releases r JOIN artists a ON a.id = r.artist_id "
            "WHERE a.subscription IN ('subscribed', 'notify') "
            "ORDER BY r.release_date"
        ).fetchall()
    finally:
        conn.close()

    today = date.today()
    results = []
    for row in rows:
        item = _dated_item(row, today)
        if item is None or (not include_past and item["days_until"] < 0):
            continue
        if not start.isoformat() <= item["normalized_date"] <= end.isoformat():
            continue
        results.append(item)
    results.sort(key=_timeline_key)
    return _apply_art_overrides(results)


def upcoming_between(start, end, include_begun=False):
    """Followed artists' releases dated *start* to *end*, soonest first.

    A partial date counts as the last day of its month or year. With
    *include_begun*, one whose month or year starts by *end* is in range too.
    """
    today = date.today()
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT r.*, a.name AS artist_name, a.id AS artist_id, "
            "a.subscription AS subscription "
            "FROM releases r JOIN artists a ON a.id = r.artist_id "
            "WHERE a.subscription IN ('subscribed', 'notify') "
            "ORDER BY r.release_date"
        ).fetchall()
    finally:
        conn.close()

    items = []
    for row in rows:
        item = _dated_item(row, today)
        if item is None or item["normalized_date"] < start.isoformat():
            continue
        first = dates.earliest(row["release_date"]) if include_begun else None
        if item["normalized_date"] <= end.isoformat() or (first and first <= end):
            items.append(item)
    # Already out: say whether the library has it, so past weeks on the
    # Upcoming page show what was missed. One library read for all of them
    # (owned_indexes counts albums filed under a joint credit too).
    past = [i for i in items if i["days_until"] <= 0]
    owned = db.owned_indexes([i["artist_id"] for i in past])
    for item in past:
        lib_rows, links = owned[item["artist_id"]]
        keys, _sources, _formats = db.match_owned(lib_rows, links, item.get("mbid"), item.get("title") or "")
        item["owned"] = bool(keys)
    items.sort(key=_timeline_key)
    _apply_art_overrides(items)
    return items
