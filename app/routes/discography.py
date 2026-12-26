"""One artist's records: discography, ownership links, top tracks, artwork."""

from flask import (
    abort,
    Blueprint,
    jsonify,
    request,
)

from .. import (
    album as album_detail,
    artcache,
    artreview,
    artistart,
    db,
    exclusives,
    gaps,
    metadata,
    musicbrainz,
    plugins,
    ratelimit,
    tracker,
    wishlist,
)
from ..log import caught
from ..routes.artists import _purge_on_unfollow
from ..tracks import _top_tracks_limit, audio_lookups_paused, top_tracks_playable

bp = Blueprint("discography", __name__)


@bp.route("/api/artists/<int:artist_id>/artwork")
def api_artist_artwork(artist_id):
    """Every image the app can offer for this artist, and which one is in use.

    ``?refresh=1`` asks the sources again instead of answering from the cache.
    """
    refresh = request.args.get("refresh") in ("1", "true", "yes")
    found = artistart.options(artist_id, refresh=refresh)
    if found is None:
        return jsonify({"error": "artist not found"}), 404
    return jsonify(found)


@bp.route("/api/artists/<int:artist_id>/artwork", methods=["POST"])
def api_set_artist_artwork(artist_id):
    """Use one image as this artist's artwork, or go back to automatic.

    Body: {"url": "https://..."} to pick one (it is then left alone by every
    refresh), or {"url": null} to clear the choice and let the backfill pick.
    """
    payload = request.get_json(silent=True) or {}
    try:
        chosen = artistart.pick(artist_id, payload.get("url"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    # Pull the bytes into the local art cache now, so the page shows it from
    # disk and a source that later rots doesn't take the picture with it.
    if chosen:
        tracker.warm_art_async([chosen])
    return jsonify({"id": artist_id, "image_url": chosen, "locked": bool(chosen)})


@bp.route("/api/artists/<int:artist_id>/discography")
def api_discography(artist_id):
    """All albums/EPs/singles for an artist from MusicBrainz, fetched on demand.

    Grouped and ordered Albums -> EPs -> Singles (newest first within each).
    Only this route calls MusicBrainz for the full list, so it happens when the
    user opens the artist page -- not during scans or background refreshes.
    """
    conn = db.get_connection()
    try:
        artist = conn.execute(
            "SELECT * FROM artists WHERE id = ?", (artist_id,)
        ).fetchone()
    finally:
        conn.close()
    if artist is None:
        abort(404)

    mbid = artist["mbid"]
    try:
        if not mbid:
            mbid = musicbrainz.resolve_mbid(artist["name"])
            if mbid:
                with db._write_lock:
                    conn = db.get_connection()
                    try:
                        conn.execute(
                            "UPDATE artists SET mbid = ? WHERE id = ?",
                            (mbid, artist_id),
                        )
                        conn.commit()
                    finally:
                        conn.close()
        if not mbid:
            return jsonify({"error": "no MusicBrainz match", "mbid": None,
                            "groups": {"album": [], "ep": [], "single": []}})

        items = musicbrainz.fetch_discography(mbid, force=request.args.get("refresh") == "1")
    except ratelimit.Throttled:
        # Longer than a page may wait (a busy service, or a composer with
        # thousands of records): the worker has the time, and stores the list.
        tracker.enqueue_artist(artist_id, front=True)
        return jsonify({"error": "MusicBrainz needs more time for this artist. The list is "
                                 "being fetched in the background: try again in a minute.",
                        "mbid": mbid, "groups": {"album": [], "ep": [], "single": []}}), 503
    except Exception as exc:  # noqa: BLE001 - report fetch failures to the UI
        caught("report fetch failures to the UI")
        return jsonify({"error": str(exc), "mbid": mbid,
                        "groups": {"album": [], "ep": [], "single": []}}), 502

    # Map a library/source key to a human label ('manual' -> "Manual").
    src_labels = {p.key: p.display_label() for p in plugins.get_plugins("library")}
    src_labels.setdefault("manual", "Manual")
    groups, owned_counts = album_detail.group_discography(artist_id, items, src_labels)

    # Cache the per-type totals + owned subset on the artist so the Artists list
    # can show owned/total ("missing") without re-fetching the discography.
    totals = album_detail.counted_totals(groups)
    db.set_discography_counts(artist_id, totals["album"], totals["ep"], totals["single"])
    db.set_owned_counts(artist_id, owned_counts["album"], owned_counts["ep"], owned_counts["single"])

    # Warm EP/single covers in the background: those tabs aren't visible when
    # the artist page opens, so their art would otherwise only start
    # downloading when the tab is clicked. Cached/negative-cached URLs return
    # instantly, so repeat visits cost nothing.
    tracker.warm_art_async(
        [it.get("image_url") for it in groups["ep"] + groups["single"]]
    )

    return jsonify({"mbid": mbid, "groups": groups,
                    "counts": {k: len(v) for k, v in groups.items()}})


@bp.route("/api/releases/<mbid>/not-interested", methods=["POST", "DELETE"])
def api_release_not_interested(mbid):
    """Mark a release group "not interested" (POST) or undo that (DELETE).

    It stays on the artist page but leaves the owned/total counts and Missing.
    The counts of every artist it belongs to (a release group can have
    several) are recomputed now; Missing is rebuilt in the background.
    """
    mbid = (mbid or "").strip()
    if not mbid:
        return jsonify({"error": "mbid is required"}), 400
    db.set_release_skipped(mbid, request.method == "POST")
    for aid in db.artists_with_release(mbid):
        album_detail.recount(aid)
    gaps.invalidate()
    gaps.rebuild_async(force=True)
    return jsonify({"mbid": mbid, "not_interested": request.method == "POST"})


@bp.route("/api/artists/<int:artist_id>/album-links")
def api_album_links(artist_id):
    """What the library holds for this artist, and what it's matched to.

    Feeds the match dialog: every library album with the release group it
    currently counts as (by title, by id, or because it was linked by hand),
    plus every release group in the discography and which album answered for
    it. Read-only, and no network: the discography comes from what's stored.
    """
    conn = db.get_connection()
    try:
        artist = conn.execute(
            "SELECT id, name, mbid FROM artists WHERE id = ?", (artist_id,)
        ).fetchone()
    finally:
        conn.close()
    if artist is None:
        return jsonify({"error": "artist not found"}), 404

    owned_rows, links = db.owned_index(artist_id)
    alt_index = db.alt_key_index(owned_rows)
    src_labels = {p.key: p.display_label() for p in plugins.get_plugins("library")}
    src_labels.setdefault("manual", "Manual")
    items = musicbrainz.cached_discography(artist["mbid"]) or []

    releases = []
    matched_by_album = {}
    for item in items:
        keys, sources, formats = db.match_owned(
            owned_rows, links, item.get("mbid"), item.get("title"), alt_index
        )
        best = None
        for label in formats:
            best = gaps.better_quality(best, label)
        for key in keys:
            matched_by_album.setdefault(key, []).append(item.get("title"))
        releases.append({
            "mbid": item.get("mbid"),
            "title": item.get("title"),
            "type": item.get("primary_type"),
            "release_date": item.get("release_date"),
            "owned": bool(sources),
            "matched_albums": sorted(keys),
            "format": best,
            "linked": any(
                links.get((key, item.get("mbid"))) == 1 for key in keys
            ),
        })

    # Named for what it is, not "library": the module of that name is imported
    # above, and shadowing it inside a route is how a later edit breaks.
    owned = []
    for key, entry in sorted(owned_rows.items()):
        best = None
        for label in entry["formats"]:
            best = gaps.better_quality(best, label)
        owned.append({
            "album_key": key,
            "sources": sorted(src_labels.get(s, s) for s in entry["sources"]),
            "format": best,
            "matched_releases": sorted(matched_by_album.get(key, [])),
            "links": [
                {"rg_mbid": rg, "linked": bool(state)}
                for (album_key, rg), state in sorted(links.items())
                if album_key == key
            ],
        })
    return jsonify({"artist": artist["name"], "library": owned,
                    "releases": releases})


@bp.route("/api/artists/<int:artist_id>/album-links", methods=["POST"])
def api_set_album_link(artist_id):
    """Connect a library album to a release group, or disconnect the two.

    Body: {"album_key": ..., "rg_mbid": ..., "linked": true|false|null}.
    True says they're the same record (which beats every title rule), false
    says they aren't (which blocks the loose title match), null forgets the
    instruction and goes back to matching by name.
    """
    payload = request.get_json(silent=True) or {}
    album_key = (payload.get("album_key") or "").strip().lower()
    rg_mbid = (payload.get("rg_mbid") or "").strip()
    if not album_key or not rg_mbid:
        return jsonify({"error": "album_key and rg_mbid are required"}), 400
    linked = payload.get("linked", True)
    if linked is not None:
        linked = bool(linked)
    db.set_album_link(artist_id, album_key, rg_mbid, linked)
    # Ownership just changed, so the missing/incomplete table is stale.
    gaps.invalidate()
    return jsonify({"album_key": album_key, "rg_mbid": rg_mbid, "linked": linked})


@bp.route("/api/artists/<int:artist_id>/exclusives")
def api_artist_exclusives(artist_id):
    """How many songs each of this artist's EPs/singles keeps off the albums.

    Tracklists are read one release at a time, so the first call for an artist
    starts a background pass and answers running=True; the page polls. Keyed to
    the artist's discography, so it only ever runs again when that changes.
    """
    state = exclusives.status(artist_id)
    if state is None:
        return jsonify({"error": "artist not found"}), 404
    return jsonify(state)


@bp.route("/api/artists/<int:artist_id>/top-tracks")
def api_artist_top_tracks(artist_id):
    """The artist's best-known tracks, each with a 30-second sample if one exists.

    Names and playcounts come from Last.fm; the sample URLs from the keyless
    catalogues (see app/preview.py). Both are stored, so this is one round trip
    per artist ever -- the first open pays for the lookups, later ones don't.
    """
    conn = db.get_connection()
    try:
        row = conn.execute(
            "SELECT name FROM artists WHERE id = ?", (artist_id,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return jsonify({"error": "artist not found"}), 404
    paused = audio_lookups_paused()
    return jsonify({"artist": row["name"], "paused": paused,
                    "tracks": top_tracks_playable(row["name"], _top_tracks_limit(),
                                                  cached_only=paused)})


@bp.route("/api/artist-top-tracks")
def api_artist_top_tracks_by_name():
    """The same as /api/artists/<id>/top-tracks, for any artist name.

    Discover plays a release's tracks, and for a record that isn't out yet
    (nothing on it to play) falls back to these -- for artists who aren't in
    the library too. Params: artist, limit (1-10, default 5).
    """
    artist = (request.args.get("artist") or "").strip()
    if not artist:
        return jsonify({"error": "artist is required"}), 400
    paused = audio_lookups_paused()
    return jsonify({"artist": artist, "paused": paused,
                    "tracks": top_tracks_playable(artist, _top_tracks_limit(),
                                                  cached_only=paused)})


@bp.route("/api/artists/<int:artist_id>/albums/owned", methods=["POST"])
def api_set_album_owned(artist_id):
    """Manually mark/unmark an album as owned.

    Body: {"title": "...", "owned": true/false, "mbid": "<release-group id>"?}.
    """
    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip()
    if not title:
        return jsonify({"error": "title required"}), 400
    owned = bool(payload.get("owned"))
    rg_mbid = (payload.get("mbid") or "").strip() or None
    db.set_owned(artist_id, title, owned, rg_mbid)
    _owned_changed(artist_id, owned)
    return jsonify({"title": title, "owned": owned})


def _owned_changed(artist_id, owned):
    db.invalidate_joint_credits()
    album_detail.recount(artist_id)
    gaps.invalidate()
    # Marked owned by hand: off the Wanted list too.
    if owned:
        wishlist.prune_owned()


_BULK_OWNED_MAX = 1000


@bp.route("/api/artists/<int:artist_id>/albums/owned/bulk", methods=["POST"])
def api_set_albums_owned(artist_id):
    """Manually mark/unmark several albums at once, all or none.

    Body: {"items": [{"title": "...", "mbid": "<release-group id>"?}, ...],
    "owned": true/false}. At most 1,000 items.
    """
    payload = request.get_json(silent=True) or {}
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        return jsonify({"error": "items required"}), 400
    if len(items) > _BULK_OWNED_MAX:
        return jsonify({"error": f"at most {_BULK_OWNED_MAX} items at a time"}), 400
    albums = []
    for item in items:
        title = item.get("title") if isinstance(item, dict) else None
        if not isinstance(title, str) or not title.strip():
            return jsonify({"error": "every item needs a title"}), 400
        albums.append((title.strip(), str(item.get("mbid") or "").strip() or None))
    owned = bool(payload.get("owned"))
    db.set_owned_many(artist_id, albums, owned)
    _owned_changed(artist_id, owned)
    return jsonify({"count": len(albums), "owned": owned})


@bp.route("/api/artists/track-by-name", methods=["POST"])
def api_track_by_name():
    """Start monitoring an artist by name (used by the Discover page).

    Body: {"name": "Artist", "state": "subscribed|notify|none"}. Following states
    create the artist if needed and queue a metadata fetch; "none" unfollows an
    existing artist (and is a no-op if they aren't in the library).
    """
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    state = payload.get("state") or "subscribed"
    if not name:
        return jsonify({"error": "name is required"}), 400
    if state not in ("subscribed", "notify", "none"):
        state = "subscribed"

    monitor_types = db.normalize_monitor_types(db.get_setting("default_monitor_types"))
    with db._write_lock:
        conn = db.get_connection()
        try:
            existing = conn.execute(
                "SELECT id FROM artists WHERE id = ?", (db.find_artist_id(conn, name),)
            ).fetchone()
            if existing:
                artist_id = existing["id"]
                # Unfollowing leaves the artist (and any ignored flag) alone;
                # following also un-ignores so they show in the library again.
                if state == "none":
                    conn.execute(
                        "UPDATE artists SET subscription = 'none' WHERE id = ?", (artist_id,)
                    )
                else:
                    conn.execute(
                        "UPDATE artists SET subscription = ?, ignored = 0 WHERE id = ?",
                        (state, artist_id),
                    )
                created = False
            elif state == "none":
                return jsonify({"id": None, "name": name, "subscription": "none", "created": False})
            else:
                cur = conn.execute(
                    "INSERT INTO artists (name, sort_name, subscription, "
                    "monitor_types, track_count) VALUES (?, ?, ?, ?, 0)",
                    (name, name.lower(), state, monitor_types),
                )
                artist_id = cur.lastrowid
                created = True
            conn.commit()
        finally:
            conn.close()

    if state != "none":
        if not created:
            gaps.invalidate()  # following un-ignores
        tracker.enqueue_artist(artist_id)
    else:
        _purge_on_unfollow([artist_id])
    return jsonify({"id": artist_id, "name": name, "subscription": state, "created": created})


@bp.route("/api/artwork/search")
def api_artwork_search():
    """Artist photos for any name, from the metadata sources in order.

    For the artist whose name nothing matches: a stage name spelled with a
    Greek letter, a transliteration, a duo listed under one member. Searching
    the name the services use finds the picture the artist's own row can't.
    Params: q (the name to search for).
    """
    query = (request.args.get("q") or "").strip()
    if not query:
        return jsonify({"error": "q is required"}), 400
    return jsonify({
        "query": query,
        "options": metadata.artist_images(query),
    })


@bp.route("/api/artwork/review")
def api_artwork_review():
    """Artists whose artwork is missing or won't load, for review by hand.

    ``?dismissed=1`` includes the ones set aside; ``limit`` / ``offset`` page
    through, and ``limit=0`` answers with the counts alone. ``ready`` is false
    until an artwork pass has run at least once, which is when the list means
    anything.
    """
    include = request.args.get("dismissed") == "1"
    ids = None
    if request.args.get("ids"):
        ids = [int(x) for x in request.args["ids"].split(",") if x.strip().isdigit()]
    try:
        limit = max(0, min(int(request.args.get("limit", 25)), 200))
    except ValueError:
        limit = 25
    try:
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        offset = 0
    return jsonify(artreview.needs_artwork(
        limit=limit, offset=offset, include_dismissed=include, ids=ids))


@bp.route("/api/artwork/review/dismiss", methods=["POST"])
def api_artwork_review_dismiss():
    """Set an artist aside, or bring them back.

    Body: {"artist_id": n} to dismiss, {"artist_id": n, "restore": true} to
    undo one, {"restore": true} to bring all of them back.
    """
    payload = request.get_json(silent=True) or {}
    artist_id = payload.get("artist_id")
    if payload.get("restore"):
        return jsonify({"restored": artreview.restore(artist_id)})
    if not isinstance(artist_id, int):
        return jsonify({"error": "artist_id is required"}), 400
    return jsonify({"dismissed": artreview.dismiss(artist_id)})


@bp.route("/api/artwork/status")
def api_artwork_status():
    """How much of the followed library's artwork is already on disk."""
    return jsonify({**artcache.coverage(), **artcache.get_state()})


@bp.route("/api/artwork/warm", methods=["POST"])
def api_artwork_warm():
    """Fetch every followed artist's image into the on-disk cache.

    Body: {"force": true} re-fetches images already cached, {"stop": true}
    halts a run.
    """
    payload = request.get_json(silent=True) or {}
    if payload.get("stop"):
        artcache.stop()
        return jsonify(artcache.get_state())
    started = artcache.start(force=bool(payload.get("force")))
    return jsonify({"started": started, **artcache.get_state()})
