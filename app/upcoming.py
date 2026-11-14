"""Followed artists' releases by date: the rows behind /api/upcoming and the calendar."""

from datetime import date, timedelta


from . import (
    album as album_detail,
    db,
    gaps,
)


# --- helpers ----------------------------------------------------------------

def _normalize_date(value):
    """Expand a partial 'YYYY' or 'YYYY-MM' date to a comparable full date."""
    if not value:
        return None
    parts = value.split("-")
    year = parts[0]
    month = parts[1] if len(parts) > 1 else "01"
    day = parts[2] if len(parts) > 2 else "01"
    try:
        return date(int(year), int(month), int(day))
    except (ValueError, IndexError):
        return None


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
        normalized = _normalize_date(row["release_date"])
        if normalized is None:
            continue
        if not include_past and normalized < today:
            continue
        if normalized < start or normalized > end:
            continue
        item = _row_to_dict(row)
        item["normalized_date"] = normalized.isoformat()
        item["days_until"] = (normalized - today).days
        results.append(item)
    return _apply_art_overrides(results)


def upcoming_between(start, end):
    """Followed artists' releases dated *start* to *end*, soonest first."""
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
        nd = _normalize_date(row["release_date"])
        if nd is None or nd < start or nd > end:
            continue
        item = _row_to_dict(row)
        item["normalized_date"] = nd.isoformat()
        item["days_until"] = (nd - today).days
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
    items.sort(key=lambda r: r["normalized_date"])
    _apply_art_overrides(items)
    return items
