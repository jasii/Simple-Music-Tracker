"""Adding artists (by name, by MusicBrainz link, from a suggestion) and merging duplicates."""

import sqlite3

from flask import (
    Blueprint,
    jsonify,
    request,
)

from .. import (
    db,
    duplicates,
    musicbrainz,
    similar,
    tracker,
)
from ..log import caught

bp = Blueprint("artists_add", __name__)


@bp.route("/api/artists/duplicates")
def api_artist_duplicates():
    """Artists that look like the same person, with a suggested merge target.

    ``?dismissed=1`` includes the ones already waved away.
    """
    include = request.args.get("dismissed") == "1"
    return jsonify({
        "groups": duplicates.suggestions(include_dismissed=include),
        "dismissed": duplicates.dismissed_count(),
    })


@bp.route("/api/artists/duplicates/dismiss", methods=["POST"])
def api_artist_duplicates_dismiss():
    """Remember that a suggested group is not one artist.

    Body: {"key": "...", "signature": "..."} to dismiss, plus "undo": true to
    bring it back, or {"all": true} with undo to clear every dismissal.
    """
    payload = request.get_json(silent=True) or {}
    key = (payload.get("key") or "").strip()
    if payload.get("undo"):
        duplicates.restore(None if payload.get("all") else key)
        return jsonify({"restored": key or "all"})
    signature = (payload.get("signature") or "").strip()
    if not key or not signature:
        return jsonify({"error": "key and signature are required"}), 400
    duplicates.dismiss(key, signature)
    return jsonify({"dismissed": key})


@bp.route("/api/artists/<int:artist_id>/merge", methods=["POST"])
def api_merge_artists(artist_id):
    """Merge one or more source artists into this (target) artist.

    Body: {"source_ids": [..], "name": "<optional chosen name>"}. Releases and
    track counts move to the target, which keeps its subscription, monitor types
    and ignore state; the resulting name is the target's unless *name* is given.
    Source artists are then deleted.
    """
    payload = request.get_json(silent=True) or {}
    source_ids = [int(i) for i in (payload.get("source_ids") or []) if str(i).isdigit()]
    source_ids = [i for i in source_ids if i != artist_id]
    chosen_name = (payload.get("name") or "").strip()
    if not source_ids:
        return jsonify({"error": "no source artists to merge"}), 400

    with db._write_lock:
        conn = db.get_connection()
        try:
            target = conn.execute(
                "SELECT * FROM artists WHERE id = ?", (artist_id,)
            ).fetchone()
            if target is None:
                return jsonify({"error": "target artist not found"}), 404

            merged = 0
            target_mbid = target["mbid"]
            for sid in source_ids:
                source = conn.execute(
                    "SELECT * FROM artists WHERE id = ?", (sid,)
                ).fetchone()
                if source is None:
                    continue
                # Move releases; UPDATE OR IGNORE leaves duplicates (same mbid)
                # behind on the source, to be removed with it below.
                conn.execute(
                    "UPDATE OR IGNORE releases SET artist_id = ? WHERE artist_id = ?",
                    (artist_id, sid),
                )
                # Move owned albums + remembered folders to the target so the
                # merged-in records (and future rescans) follow the artist;
                # OR IGNORE drops rows the target already has, the leftover dupes
                # go with the source DELETE below.
                conn.execute(
                    "UPDATE OR IGNORE owned_albums SET artist_id = ? WHERE artist_id = ?",
                    (artist_id, sid),
                )
                conn.execute("DELETE FROM owned_albums WHERE artist_id = ?", (sid,))
                conn.execute(
                    "UPDATE OR IGNORE artist_folders SET artist_id = ? WHERE artist_id = ?",
                    (artist_id, sid),
                )
                conn.execute("DELETE FROM artist_folders WHERE artist_id = ?", (sid,))
                conn.execute(
                    "UPDATE scanned_files SET artist_id = ? WHERE artist_id = ?",
                    (artist_id, sid),
                )
                # Fold each source per-library track count into the target's, then
                # recompute below; clears the source's stats rows too.
                for srow in conn.execute(
                    "SELECT source, track_count FROM artist_library_stats WHERE artist_id = ?",
                    (sid,),
                ).fetchall():
                    db.set_library_stat(conn, artist_id, srow["source"], srow["track_count"], increment=True)
                conn.execute("DELETE FROM artist_library_stats WHERE artist_id = ?", (sid,))
                if not target_mbid and source["mbid"]:
                    target_mbid = source["mbid"]
                conn.execute("DELETE FROM artists WHERE id = ?", (sid,))
                merged += 1

            # Track count is the sum of the (now-merged) per-library stats.
            db.recompute_track_count(conn, artist_id)

            if target_mbid and target_mbid != target["mbid"]:
                conn.execute(
                    "UPDATE artists SET mbid = ? WHERE id = ?",
                    (target_mbid, artist_id),
                )
            # Apply the chosen display name (sources are gone, so the only
            # possible sort_name clash is a different artist -- ignore if so).
            if chosen_name and chosen_name != target["name"]:
                try:
                    conn.execute(
                        "UPDATE artists SET name = ?, sort_name = ? WHERE id = ?",
                        (chosen_name, chosen_name.lower(), artist_id),
                    )
                except sqlite3.IntegrityError:
                    pass
            conn.commit()

            final = conn.execute(
                "SELECT name FROM artists WHERE id = ?", (artist_id,)
            ).fetchone()
        finally:
            conn.close()

    db.invalidate_joint_credits()
    return jsonify({"id": artist_id, "merged": merged, "name": final["name"]})


@bp.route("/api/artists/from-similar", methods=["POST"])
def api_add_artist_from_similar():
    """Create a library row for a suggested artist, seeded with what is known.

    Body: {"name": "Artist"}. Backs every artist name in the app that isn't in
    the library yet -- the Discover feed and calendar, the scrobble list, the
    Similar Artists rankings, the similar-artist chips on an artist page -- so a
    name always opens a page of ours rather than leaving for Last.fm. The artist
    is created *unfollowed and ignored* (browsing a suggestion should not
    silently fill the library list with artists you only looked at) and
    everything scraped for them (image, bio, Last.fm url, genre tags) is stored,
    so that information outlives the week-long suggestion cache and the page has
    content the first time it opens. The MusicBrainz id is resolved here too,
    because without it the page has no discography to show; the rest (releases,
    discography counts, art) follows on the refresh queue, which this puts the
    artist at the front of. An artist that already exists keeps their own values
    and their place in the library; only empty fields are filled in. Following
    them takes them off the Ignored page.
    """
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    if db.is_non_artist(name):
        # "Various Artists" and the other compilation credits aren't artists,
        # so they get no page and no library row.
        return jsonify({"error": "not an artist"}), 400

    info = similar.artist_info(name) or {}
    genres = ",".join(info.get("genres") or []) or None
    monitor_types = db.normalize_monitor_types(db.get_setting("default_monitor_types"))
    with db._write_lock:
        conn = db.get_connection()
        try:
            existing = conn.execute(
                "SELECT id, subscription, mbid FROM artists WHERE sort_name = ?",
                (name.lower(),),
            ).fetchone()
            if existing:
                artist_id = existing["id"]
                subscription = existing["subscription"]
                mbid = existing["mbid"]
                conn.execute(
                    "UPDATE artists SET image_url = COALESCE(image_url, ?), "
                    "bio = COALESCE(bio, ?), lastfm_url = COALESCE(lastfm_url, ?), "
                    "genres = COALESCE(genres, ?) WHERE id = ?",
                    (info.get("image_url"), info.get("bio"),
                     info.get("lastfm_url"), genres, artist_id),
                )
                created = False
            else:
                # Created ignored: opening a suggestion shouldn't pad the
                # library list with artists you merely looked at. Everything
                # fetched about them is kept, and the Ignored page brings them
                # back instantly -- following one un-ignores it.
                cur = conn.execute(
                    "INSERT INTO artists (name, sort_name, lastfm_url, image_url, "
                    "bio, genres, subscription, monitor_types, track_count, ignored) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'none', ?, 0, 1)",
                    (name, name.lower(), info.get("lastfm_url"),
                     info.get("image_url"), info.get("bio"), genres, monitor_types),
                )
                artist_id = cur.lastrowid
                subscription = "none"
                mbid = None
                created = True
            conn.commit()
        finally:
            conn.close()

    # Resolve MusicBrainz inline rather than leaving it to the queue: it is one
    # paced, cached search, and it is what turns the page from a name into a
    # discography. A MusicBrainz outage still opens the page.
    if not mbid:
        try:
            mbid = musicbrainz.resolve_mbid(name)
        except Exception:  # noqa: BLE001 - the page matters more than the id
            caught("the page matters more than the id", expected=True)
            mbid = None
        if mbid:
            with db._write_lock:
                conn = db.get_connection()
                try:
                    conn.execute(
                        "UPDATE artists SET mbid = COALESCE(mbid, ?) WHERE id = ?",
                        (mbid, artist_id),
                    )
                    conn.commit()
                finally:
                    conn.close()

    tracker.warm_art_async([info.get("image_url")])
    # Front of the queue: someone is sitting on this page waiting for it to
    # fill in, so it shouldn't wait behind a bulk refresh pass.
    tracker.enqueue_artist(artist_id, front=True)
    return jsonify(
        {
            "id": artist_id,
            "name": name,
            "created": created,
            "ignored": created,
            "subscription": subscription,
            "mbid": mbid,
            "genres": info.get("genres") or [],
        }
    )


@bp.route("/api/artists/add", methods=["POST"])
def api_add_artist():
    """Start monitoring an artist from a pasted MusicBrainz link (or raw MBID).

    Body: {"link": "https://musicbrainz.org/artist/<mbid>", "state": "subscribed"}.
    Creates the artist if it isn't already in the library (track_count 0), sets
    the subscription, and kicks off a metadata fetch.
    """
    payload = request.get_json(silent=True) or {}
    link = payload.get("link") or payload.get("mbid") or payload.get("url") or ""
    state = payload.get("state") or "subscribed"
    if state not in ("subscribed", "notify"):
        return jsonify({"error": "state must be 'subscribed' or 'notify'"}), 400

    mbid = musicbrainz.extract_mbid(link)
    if not mbid:
        return jsonify({"error": "no MusicBrainz artist id found in that link"}), 400

    # Release types to monitor; default to the configured global default.
    if payload.get("types"):
        monitor_types = db.normalize_monitor_types(payload["types"])
    else:
        monitor_types = db.normalize_monitor_types(
            db.get_setting("default_monitor_types")
        )

    # Look up the canonical name from MusicBrainz.
    info = musicbrainz.lookup_artist(mbid)
    if not info:
        return jsonify({"error": "artist not found on MusicBrainz"}), 404

    with db._write_lock:
        conn = db.get_connection()
        try:
            # Match an existing row by MBID first, then by name.
            existing = conn.execute(
                "SELECT id FROM artists WHERE mbid = ? OR sort_name = ?",
                (mbid, info["name"].lower()),
            ).fetchone()
            if existing:
                artist_id = existing["id"]
                conn.execute(
                    "UPDATE artists SET subscription = ?, monitor_types = ?, "
                    "mbid = COALESCE(mbid, ?) WHERE id = ?",
                    (state, monitor_types, mbid, artist_id),
                )
                created = False
            else:
                cur = conn.execute(
                    "INSERT INTO artists (name, sort_name, mbid, subscription, "
                    "monitor_types, track_count) VALUES (?, ?, ?, ?, ?, 0)",
                    (info["name"], info["name"].lower(), mbid, state, monitor_types),
                )
                artist_id = cur.lastrowid
                created = True
            conn.commit()
        finally:
            conn.close()

    tracker.enqueue_artist(artist_id)
    return jsonify(
        {
            "id": artist_id,
            "name": info["name"],
            "mbid": mbid,
            "subscription": state,
            "monitor_types": monitor_types.split(","),
            "created": created,
        }
    )
