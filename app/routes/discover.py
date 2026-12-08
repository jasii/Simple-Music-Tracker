"""Discover, Wanted, similar artists and the Last.fm tab."""

import re
import time

from flask import (
    Blueprint,
    jsonify,
    request,
)

from .. import (
    db,
    digest,
    names,
    prewarm,
    similar,
    similar_enrich,
    similar_scan,
    topartists,
    wishlist,
)
from ..plugins import notifier
from ..discover_feed import _discover_history_months, _discover_plugins, discover_feed

bp = Blueprint("discover", __name__)


@bp.route("/api/discover/sources")
def api_discover_sources():
    """List the available discovery sources and whether each is configured."""
    return jsonify({"sources": [
        {"key": p.key, "label": p.display_label(), "configured": p.configured()}
        for p in _discover_plugins()
    ]})


@bp.route("/api/discover/releases")
def api_discover_releases():
    """Merged releases from every configured discovery source. ?refresh=1 re-fetches.

    Each item is tagged with its `source` / `source_label`; the response also
    reports per-source status (configured / count / any error).

    Always returns immediately from the persisted DB cache. A source is
    refreshed in the background (never inline) when its cache is stale/empty, or
    when asked: ?refresh=<source-key> for one, ?refresh=all (or =1) for every
    source. Each source reports `refreshing` so the page can poll until done.
    """
    sources, items = discover_feed(request.args.get("refresh"))
    resp = jsonify({
        "sources": sources,
        "count": len(items),
        "items": items,
        "refreshing": any(s.get("refreshing") for s in sources),
        # Rows first listed after this are "new since your last visit".
        "last_visit": _visit_setting("discover_prev_visit"),
        # How far back the feed keeps releases (Settings > Discovery), so the
        # page's "show past weeks" never offers more than is there.
        "history_months": _discover_history_months(),
    })
    # The page polls this every few seconds while sources refresh; most polls
    # find nothing new. The ETag (a hash of the body) lets it ask "changed?"
    # and get an empty 304 instead of half a megabyte it already has.
    resp.add_etag()
    return resp.make_conditional(request)


def _visit_setting(key):
    try:
        return float(db.get_setting(key) or 0) or None
    except (TypeError, ValueError):
        return None


# A reload, or coming back within this long, is the same visit: the rows
# marked new stay marked instead of vanishing on the second look.
_VISIT_GAP_S = 30 * 60


@bp.route("/api/discover/visit", methods=["POST"])
def api_discover_visit():
    """Record a look at Discover. The visit before this one is what "new" is
    measured from (see last_visit on /api/discover/releases)."""
    now = time.time()
    last = _visit_setting("discover_last_visit")
    if not last or now - last > _VISIT_GAP_S:
        db.set_setting("discover_prev_visit", str(last or now))
    db.set_setting("discover_last_visit", str(now))
    return jsonify({"last_visit": _visit_setting("discover_prev_visit")})


@bp.route("/api/discover/unseen")
def api_discover_unseen():
    """How many Discover releases have appeared since the last visit (nav badge)."""
    last = _visit_setting("discover_last_visit")
    if not last:
        return jsonify({"count": 0})
    _sources, items = discover_feed(kick=False)
    return jsonify({"count": sum(1 for it in items if (it.get("first_seen") or 0) > last)})


@bp.route("/api/heard", methods=["POST", "DELETE"])
def api_heard():
    """Mark a release as listened to (POST) or not (DELETE). Body: {artist, album?}."""
    payload = request.get_json(silent=True) or {}
    ok = db.mark_heard(payload.get("artist"), payload.get("album"),
                       heard=request.method == "POST")
    if not ok:
        return jsonify({"error": "artist is required"}), 400
    return jsonify({"heard": request.method == "POST"})


@bp.route("/api/wishlist", methods=["GET", "POST", "DELETE"])
def api_wishlist():
    """Releases saved for later.

    GET lists them; POST {artist, album, mbid?, release_date?, image?} saves
    one; DELETE {artist, album} forgets one. Each saved release is announced
    on its release day (the "Saved release out today" event).
    """
    if request.method == "GET":
        return jsonify({"items": db.list_wishlist(),
                        "autograb": wishlist.autograb()})
    payload = request.get_json(silent=True) or {}
    if request.method == "DELETE":
        return jsonify({"removed": db.remove_wishlist(
            artist=payload.get("artist"), album=payload.get("album"))})
    row = db.add_wishlist(payload.get("artist"), payload.get("album"),
                          payload.get("mbid"), payload.get("release_date"),
                          payload.get("image"))
    if row is None:
        return jsonify({"error": "artist and album are required"}), 400
    return jsonify({"item": row})


@bp.route("/api/wishlist/<int:item_id>", methods=["DELETE"])
def api_wishlist_delete(item_id):
    return jsonify({"removed": db.remove_wishlist(item_id)})


@bp.route("/api/discover/digest")
def api_discover_digest():
    """What the weekly digest would send right now, and when it next goes."""
    rows = digest.picks()
    title, message = digest.compose(rows) if rows else ("", "")
    when = digest.next_run()
    return jsonify({
        "enabled": digest.enabled(),
        "next_run": when.timestamp() if when else None,
        "title": title,
        "message": message,
        "subscribers": len(notifier.subscribers(digest.EVENT)),
    })


@bp.route("/api/discover/digest/send", methods=["POST"])
def api_discover_digest_send():
    """Send the weekly digest now."""
    return jsonify(digest.send())


@bp.route("/api/discover/genres", methods=["POST"])
def api_discover_genres():
    """Look up genre tags for every Discover artist that has none yet.

    Runs as the same background lookup as the Similar Artists one (its
    progress is /api/similar/enrich/status).
    """
    _sources, items = discover_feed(kick=False)
    names = []
    seen = set()
    for it in items:
        name = (it.get("artist") or "").strip()
        if name and not it.get("artist_genres") and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    started = similar_enrich.start(names=names) if names else False
    state = similar_enrich.get_state()
    state["started"] = started
    state["missing"] = len(names)
    return jsonify(state)


@bp.route("/api/discover/ignores", methods=["GET", "POST"])
def api_discover_ignores():
    """Discover-page ignore rules.

    GET lists them; POST {"artist": ..., "album"?: ...} adds one (album omitted
    or blank hides the whole artist from the feed).
    """
    if request.method == "GET":
        return jsonify({"ignores": db.list_discover_ignores()})
    payload = request.get_json(silent=True) or {}
    added = db.add_discover_ignore(payload.get("artist"), payload.get("album"))
    if added is None:
        return jsonify({"error": "artist is required"}), 400
    return jsonify({"added": added, "ignores": db.list_discover_ignores()})


@bp.route("/api/discover/ignores/<int:ignore_id>", methods=["DELETE"])
def api_discover_ignore_delete(ignore_id):
    removed = db.remove_discover_ignore(ignore_id)
    return jsonify({"removed": removed})


@bp.route("/api/similar/artist")
def api_similar_artist():
    """Who sounds like one artist, from every similar-artist source.

    Params: artist. The suggestions are recorded on the way past, which is
    what builds the "worth checking out" ranking on Discover.
    """
    name = (request.args.get("artist") or "").strip()
    suggestions, suggestion_sources = similar.collect(name) if name else ([], [])
    _attach_local_artist_ids(suggestions)
    return jsonify({
        "artists": suggestions,
        "source": ", ".join(suggestion_sources) or None,
    })


@bp.route("/api/discover/top-artists")
@bp.route("/api/lastfm/top-artists")
def api_top_artists():
    """The user's most-played artists (ListenBrainz or Last.fm, see
    app/topartists.py), flagged against the library.

    Params: period (overall|7day|1month|3month|6month|12month), limit,
    unowned=1 to drop the ones already in the library. Cached server-side for
    a few hours, so switching periods is cheap. `state` says why the list may
    be empty: stats_not_ready (ListenBrainz hasn't calculated them yet),
    unavailable, pro_required (Last.fm) or not_configured.
    """
    period = request.args.get("period") or "overall"
    unowned = request.args.get("unowned") == "1"
    # Asking for the ones not in the library digs deeper (up to 1000): most
    # of a top 200 is usually owned, which left a handful.
    try:
        limit = min(int(request.args.get("limit", 1000 if unowned else 200)), 1000)
    except ValueError:
        limit = 200
    result = topartists.top_artists(period=period, limit=limit)
    artists = result["artists"]
    _attach_local_artist_ids(artists)
    if unowned:
        artists = _drop_credit_owned([a for a in artists if not a.get("owned")])
    # Artists ignored on Discover (a podcast, a band's old name) stay out of
    # this list too.
    ignored, _albums = db.discover_ignore_sets()
    artists = [a for a in artists if (a.get("name") or "").lower() not in ignored]
    return jsonify({
        "source": result["source"],
        "user": result["user"],
        "period": result["period"],
        "state": result["state"],
        "artists": artists,
        "configured": result["state"] != topartists.NOT_CONFIGURED,
    })


@bp.route("/api/similar/rankings")
def api_similar_rankings():
    """Suggested artists ranked by how many of your artists they're similar to,
    excluding ones you already own. Populated as artist pages are browsed.

    ``genres_known`` says for how many of them genre tags are on hand (the rest
    need the bulk lookup below before they can be filtered by genre).
    """
    known, total = db.similar_genre_coverage()
    return jsonify({
        "artists": db.similar_artist_rankings(),
        "genres_known": known,
        "genres_total": total,
    })


@bp.route("/api/similar/artist-info")
def api_similar_artist_info():
    """Details for one suggested artist, for the Similar Artists rows on
    Discover. The frontend requests these one at a time, so a page of rows
    doesn't fire a burst of lookups at the metadata sources."""
    name = (request.args.get("artist") or "").strip()
    if not name:
        return jsonify({})
    return jsonify(similar.artist_info(name))


@bp.route("/api/prewarm", methods=["POST"])
def api_prewarm():
    """Start (or stop, with {"stop": true}) the pre-load of this month's
    releases: what each one plays from, looked up ahead of time."""
    payload = request.get_json(silent=True) or {}
    if payload.get("stop"):
        prewarm.stop()
        return jsonify(prewarm.get_state())
    started = prewarm.start()
    state = prewarm.get_state()
    state["started"] = started
    return jsonify(state)


@bp.route("/api/prewarm/status")
def api_prewarm_status():
    return jsonify(prewarm.get_state())


@bp.route("/api/similar/scan", methods=["POST"])
def api_similar_scan():
    """Start (or stop, with {"stop": true}) the bulk similar-artist scan of the
    owned library. Runs in the background, rate-limited."""
    payload = request.get_json(silent=True) or {}
    if payload.get("stop"):
        similar_scan.stop()
        return jsonify(similar_scan.get_state())
    started = similar_scan.start()
    state = similar_scan.get_state()
    state["started"] = started
    return jsonify(state)


@bp.route("/api/similar/scan/status")
def api_similar_scan_status():
    return jsonify(similar_scan.get_state())


@bp.route("/api/similar/enrich", methods=["POST"])
def api_similar_enrich():
    """Start (or stop, with {"stop": true}) the bulk genre lookup for suggested
    artists, best-ranked first. Body: {"limit": 500} caps how many to look up in
    this run (0 or omitted = all of them). Rate-limited background work."""
    payload = request.get_json(silent=True) or {}
    if payload.get("stop"):
        similar_enrich.stop()
        return jsonify(similar_enrich.get_state())
    try:
        limit = int(payload.get("limit") or 0)
    except (TypeError, ValueError):
        limit = 0
    started = similar_enrich.start(limit)
    state = similar_enrich.get_state()
    state["started"] = started
    return jsonify(state)


@bp.route("/api/similar/enrich/status")
def api_similar_enrich_status():
    return jsonify(similar_enrich.get_state())


def _credit_parts(name):
    """The acts in a joint credit ("Moby & India Carney", "DJ Snake with
    Bantu"). Last.fm counts those plays under the full credit, which reads as
    an artist you don't own when you have the lead act."""
    parts = names.split_credit(name)
    # A long guest list ("Gorillaz feat. A, B, C and D") is too comma-ridden
    # to split; whoever comes before the "feat." is still the lead act.
    lead = re.split(r"\s+(?:feat\.?|ft\.?|featuring|with)\s+", name or "", maxsplit=1, flags=re.IGNORECASE)
    if len(lead) == 2 and lead[0].strip():
        parts = [*parts, lead[0].strip()]
    return parts


def _drop_credit_owned(artists):
    """*artists* without the ones where any act in the credit is in the
    library. One library query for the whole list."""
    parts_of = {id(a): _credit_parts(a.get("name")) for a in artists}
    entries = [{"name": p} for parts in parts_of.values() for p in parts]
    _attach_local_artist_ids(entries)
    owned = {(e["name"] or "").lower() for e in entries if e.get("owned")}
    return [a for a in artists if not any(p.lower() in owned for p in parts_of[id(a)])]


def _attach_local_artist_ids(entries):
    """Add artist_id / owned to each {name, ...} entry matching a library artist,
    so the UI can link internally and color owned suggestions."""
    names = {(e.get("name") or "").lower() for e in entries if e.get("name")}
    if not names:
        return
    conn = db.get_connection()
    try:
        placeholders = ",".join("?" for _ in names)
        rows = conn.execute(
            f"SELECT id, sort_name, track_count, subscription FROM artists "
            f"WHERE sort_name IN ({placeholders})",
            list(names),
        ).fetchall()
        known = {r["sort_name"]: (r["id"], r["track_count"], r["subscription"])
                 for r in rows}
    finally:
        conn.close()
    for e in entries:
        aid, tracks, sub = known.get((e.get("name") or "").lower(), (None, 0, "none"))
        e["artist_id"] = aid
        e["owned"] = bool(tracks)
        e["subscription"] = sub or "none"
