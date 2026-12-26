"""Upcoming releases, the Get Hyped playlist and the calendar feed."""

import secrets
from datetime import date, datetime, timedelta

from flask import (
    abort,
    Blueprint,
    current_app,
    jsonify,
    request,
)

from .. import (
    calendar_feed,
    db,
    digest,
    hype,
)
from ..log import caught
from ..discover_feed import _discover_history_months, _months_ago
from ..upcoming import WINDOWS, _apply_art_overrides, _dated_item, _query_upcoming, _timeline_key, upcoming_between

bp = Blueprint("upcoming", __name__)


def _app_address():
    """The configured app address, else the one this request came in on."""
    return digest.base_url() or request.url_root.rstrip("/")


@bp.route("/api/upcoming")
def api_upcoming():
    """Upcoming releases for followed artists within a window.

    ?window=day|week|next-week|month|all
    """
    window = request.args.get("window", "month")
    if window == "all":
        # Everything from today forward, far out.
        items = _query_upcoming("month", include_past=False)
        # Pull anything beyond a month too by widening the query manually.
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
        items = []
        for row in rows:
            item = _dated_item(row, today)
            if item and item["days_until"] >= 0:
                items.append(item)
        items.sort(key=_timeline_key)
        _apply_art_overrides(items)
        return jsonify({"window": "all", "count": len(items), "releases": items})

    if window not in WINDOWS:
        return jsonify({"error": "invalid window"}), 400
    items = _query_upcoming(window)
    return jsonify({"window": window, "count": len(items), "releases": items})


@bp.route("/api/upcoming/releases")
def api_upcoming_releases():
    """Releases for followed artists within an explicit date range.

    Params: from=YYYY-MM-DD (default today; "history" = the History setting),
    to=YYYY-MM-DD (default +366 days, plus releases dated only by a month or
    year that starts before then: "2027" sorts at the end of 2027, and would
    otherwise be left out for most of the year before).
    Powers the agenda (week-by-week) and calendar views. Includes past dates
    when the range asks for them (so a calendar month grid can be filled).
    """
    today = date.today()

    def _parse(arg, fallback):
        try:
            return datetime.strptime(arg, "%Y-%m-%d").date() if arg else fallback
        except ValueError:
            return fallback

    # from=history: as far back as Settings > Discovery "History (months)"
    # keeps, for the calendar view's past months.
    if request.args.get("from") == "history":
        months = _discover_history_months()
        start = _months_ago(months) if months else today
    else:
        start = _parse(request.args.get("from"), today)
    end = _parse(request.args.get("to"), today + timedelta(days=366))
    items = upcoming_between(start, end, include_begun=not request.args.get("to"))
    return jsonify({
        "from": start.isoformat(),
        "to": end.isoformat(),
        "count": len(items),
        "releases": items,
    })


@bp.route("/api/upcoming/playlist", methods=["POST"])
def api_upcoming_playlist():
    """Build the "Get Hyped" playlist on the library, for the week ahead.

    Body: {"days": 7, "per_artist": 3, "name": "Get Hyped"} -- all optional;
    each defaults to the configured value. The artists have nothing playable yet
    (their records aren't out), so what goes in is their best-known songs that
    your own server already holds.
    """
    payload = request.get_json(silent=True) or {}
    days = payload.get("days")
    if days is not None:
        try:
            days = max(1, min(int(days), 365))
        except (TypeError, ValueError):
            days = None  # fall back to the configured window
    per_artist = payload.get("per_artist")
    if per_artist is not None:
        try:
            per_artist = max(1, min(int(per_artist), 20))
        except (TypeError, ValueError):
            per_artist = None
    name = (payload.get("name") or hype.PLAYLIST_NAME).strip() or hype.PLAYLIST_NAME
    try:
        return jsonify(hype.build(days=days, per_artist=per_artist, name=name))
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 400


@bp.route("/api/upcoming/playlist")
def api_upcoming_playlist_state():
    """Whether a playlist can be written, where it would go, and what's in it."""
    plugin = next(iter(hype._targets()), None)
    tracks = []
    if plugin is not None:
        try:
            tracks = plugin.playlist_tracks(hype.PLAYLIST_NAME)
        except Exception:  # noqa: BLE001 - an unreachable server has no playlist
            caught("an unreachable server has no playlist")
            tracks = []
    return jsonify({
        "available": bool(plugin),
        "label": plugin.display_label() if plugin else None,
        "icon": plugin.icon_name() if plugin else None,
        "name": hype.PLAYLIST_NAME,
        # What's on the server now, so the page can offer to play it.
        "tracks": tracks,
        "schedule": hype.schedule_state(),
    })


# --- calendar feed ----------------------------------------------------------

@bp.route("/api/calendar")
def api_calendar_info():
    """The subscribe URL for the release calendar (token generated on demand)."""
    return jsonify({
        "url": _app_address() + "/calendar/" + calendar_feed.token() + ".ics",
    })


@bp.route("/api/calendar/reset", methods=["POST"])
def api_calendar_reset():
    """Issue a new token, breaking every existing subscription."""
    token = calendar_feed.reset_token()
    return jsonify({
        "url": _app_address() + "/calendar/" + token + ".ics",
    })


@bp.route("/calendar/<token>.ics")
def calendar_ics(token):
    """iCalendar feed of upcoming releases for followed artists."""
    expected = calendar_feed.token(create=False)
    if not expected or not secrets.compare_digest(token.encode(), expected.encode()):
        abort(404)
    body = calendar_feed.build(base_url=_app_address())
    return current_app.response_class(
        body,
        mimetype="text/calendar",
        headers={
            "Content-Disposition": 'inline; filename="releases.ics"',
            "Cache-Control": "private, max-age=1800",
        },
    )
