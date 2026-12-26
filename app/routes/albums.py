"""The album page: details for one release and its extras."""

from concurrent.futures import ThreadPoolExecutor

from flask import (
    Blueprint,
    jsonify,
    request,
)

from .. import (
    album as album_detail,
    db,
    downloads,
    exclusives,
    gaps,
    librarytrack,
    metadata,
    musicbrainz,
    ratelimit,
)
from ..log import caught
from ..tracks import _mark_hot_tracks

bp = Blueprint("albums", __name__)


def _release_types(artist_mbid, album_mbid, title):
    """(primary_type, secondary_types) for one release, from what's cached.

    Read out of the artist's stored discography only: an album page shouldn't
    wait on a rate-limited walk of MusicBrainz just to print "EP".
    """
    items = musicbrainz.cached_discography(artist_mbid) or []
    if not items:
        return None, []
    want_title = db.match_key(title)
    for item in items:
        if album_mbid and item.get("mbid") == album_mbid:
            return item.get("primary_type"), item.get("secondary_types") or []
    for item in items:
        if db.match_key(item.get("title")) == want_title:
            return item.get("primary_type"), item.get("secondary_types") or []
    return None, []


def _describe_release(data, row, artist, title):
    """Add the release type, and mark tracks no album of this artist carries.

    The unique marks reuse the per-artist pass behind the EP/single tags (see
    app/exclusives); an album's own tracks are album tracks, so only EPs and
    singles get marked.
    """
    album_mbid = (request.args.get("mbid") or "").strip() or data.get("mbid")
    primary, secondary = _release_types(row["mbid"] if row else None, album_mbid, title)
    data["primary_type"] = primary
    data["secondary_types"] = secondary
    data["unique_ready"] = False
    data["owned_covered"] = False
    # Opt-in: every song here is already on a record in the library, so count
    # it as owned (see the own_covered_releases setting).
    if row and not data.get("owned") and exclusives.covered_enabled():
        key = album_mbid or ("t:" + exclusives.track_key(title))
        if key in exclusives.covered_keys(row["id"]):
            data["owned"] = True
            data["owned_covered"] = True
    if not row or primary == "Album":
        return
    if (db.get_setting("show_unique_tags") or "true") == "false":
        return
    # Asked of the library directly, one search per track (cached, and run a
    # few at a time), so the marks are right on the first render instead of
    # waiting for the per-artist pass.
    tracks = data.get("tracks") or []
    marks = librarytrack.markers(artist, [t.get("name") for t in tracks])
    # The artist's album songs, from the per-artist pass, so a track can also
    # say "this one is on no album of theirs".
    album_keys = exclusives.album_track_keys(row["id"])
    data["unique_ready"] = True
    data["album_songs_ready"] = bool(album_keys)
    for track in tracks:
        track["unique"] = not (marks.get(track.get("name")) or {}).get("key")
        if album_keys:
            track["album_exclusive"] = (
                exclusives.track_key(track.get("name")) not in album_keys
            )
    # Still kick the per-artist pass (it feeds the discography tags), on the
    # stored discography only: an album page must not wait out a MusicBrainz
    # walk to do it.
    exclusives.status(row["id"], fetch=False)


@bp.route("/api/album")
def api_album():
    """Tracklist + previews for a release. Params: artist, title, mbid?, refresh?."""
    artist = (request.args.get("artist") or "").strip()
    title = (request.args.get("title") or "").strip()
    if not artist or not title:
        return jsonify({"error": "artist and title are required"}), 400
    # The tracklist lookup and the artist's top tracks (which mark the hot
    # ones below) are independent third-party calls, so the top tracks are
    # warmed alongside rather than after: a first view of an album waits for
    # the slower of the two, not the sum.
    with ThreadPoolExecutor(max_workers=2) as pool:
        hot_job = pool.submit(ratelimit.carry(metadata.top_tracks), artist, 50)
        detail_job = pool.submit(
            ratelimit.carry(album_detail.get_album_detail), artist, title,
            mbid=(request.args.get("mbid") or "").strip() or None,
            force=request.args.get("refresh") == "1",
        )
        data = dict(detail_job.result())
        try:
            hot_job.result()
        except Exception:  # noqa: BLE001 - hot marks are decoration
            caught("hot marks are decoration", expected=True)
            pass
    # Live (uncached) library status for this artist, so the page can show a
    # follow toggle and link the name to the artist page when it's tracked.
    conn = db.get_connection()
    try:
        row = conn.execute(
            "SELECT id, subscription, mbid FROM artists WHERE id = ?",
            (db.find_artist_id(conn, artist),),
        ).fetchone()
        owned = False
        owned_format = None
        owned_formats = []
        owned_tracks = 0
        if row:
            mbid = (request.args.get("mbid") or "").strip() or data.get("mbid")
            # The same matcher the discography uses: exact title, looser
            # title, the release's own id, or a manual link.
            owned_rows, links = db.owned_index(row["id"])
            matched_keys, sources, formats = db.match_owned(owned_rows, links, mbid, title)
            owned = bool(sources)
            owned_tracks = db.owned_track_count(owned_rows, matched_keys)
            # Several sources may hold it in different qualities; show them all.
            owned_formats = gaps.ranked_formats(formats)
            owned_format = owned_formats[0] if owned_formats else None
    finally:
        conn.close()
    data["artist_id"] = row["id"] if row else None
    data["following"] = bool(row and row["subscription"] in ("subscribed", "notify"))
    # The page's follow control needs to tell "notify" from "subscribed", and
    # an undone unfollow has to put back whichever it was.
    data["subscription"] = row["subscription"] if data["following"] else "none"
    data["owned"] = owned
    data["owned_format"] = owned_format
    data["owned_formats"] = owned_formats
    # How many of its tracks the fullest library copy has (0 = unknown), so
    # the page can say "7 of 9" and offer to fetch the rest.
    data["owned_tracks"] = owned_tracks
    # ...and how many a complete copy has: the shortest official edition, so
    # a standard-edition rip isn't short of the Japanese bonus track.
    rg = (request.args.get("mbid") or "").strip() or data.get("mbid")
    data["complete_tracks"] = None
    if owned_tracks and rg:
        try:
            data["complete_tracks"] = musicbrainz.min_track_count(rg) or None
        except Exception:  # noqa: BLE001 - the page matters more than the count
            caught("the page matters more than the count", expected=True)
    job = downloads.latest_for(artist, title)
    data["download"] = downloads.describe(job) if job else None
    data["tracks"] = _mark_hot_tracks(artist, data.get("tracks") or [])
    _describe_release(data, row, artist, title)
    return jsonify(data)


@bp.route("/api/album/extras")
def api_album_extras():
    """What the metadata sources add to one release, beyond its tracklist.

    Fetched separately from /api/album so the page renders straight away: the
    first lookup for a release can involve a slow source, and after that it's
    answered from storage. Params: artist, title, mbid?.
    """
    artist = (request.args.get("artist") or "").strip()
    title = (request.args.get("title") or "").strip()
    if not artist or not title:
        return jsonify({"error": "artist and title are required"}), 400
    mbid = (request.args.get("mbid") or "").strip() or None
    return jsonify(metadata.album_info(artist, title, mbid))
