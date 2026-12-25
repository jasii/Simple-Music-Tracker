"""The artist list and per-artist state: follow, ignore, merge, add."""

import unicodedata

import requests
from flask import (
    abort,
    Blueprint,
    jsonify,
    request,
)

from .. import (
    db,
    gaps,
    lastfm,
    maintenance,
    metadata,
    musicbrainz,
    ratelimit,
    scanner,
    tracker,
)
from ..log import caught
from ..upcoming import _query_upcoming, _row_to_dict

bp = Blueprint("artists", __name__)

VALID_STATES = {"none", "subscribed", "notify"}


# Columns for artist *lists*. Everything except `bio`, which is only rendered on
# the artist page: bios are ~1MB of the 2MB the Artists page used to download.
ARTIST_LIST_COLUMNS = (
    "id, name, sort_name, mbid, lastfm_url, image_url, genres, subscription, "
    "monitor_types, ignored, track_count, disc_albums, disc_eps, disc_singles, "
    "owned_albums, owned_eps, owned_singles, last_checked, created_at"
)


# --- JSON API ---------------------------------------------------------------

@bp.route("/api/stats")
def api_stats():
    conn = db.get_connection()
    try:
        total = conn.execute("SELECT COUNT(*) c FROM artists").fetchone()["c"]
        ignored = conn.execute(
            "SELECT COUNT(*) c FROM artists WHERE ignored = 1"
        ).fetchone()["c"]
        subscribed = conn.execute(
            "SELECT COUNT(*) c FROM artists WHERE subscription = 'subscribed'"
        ).fetchone()["c"]
        notify = conn.execute(
            "SELECT COUNT(*) c FROM artists WHERE subscription = 'notify'"
        ).fetchone()["c"]
        releases = conn.execute("SELECT COUNT(*) c FROM releases").fetchone()["c"]
    finally:
        conn.close()
    return jsonify(
        {
            "artists": total,
            "visible": total - ignored,
            "ignored": ignored,
            "subscribed": subscribed,
            "notify": notify,
            "following": subscribed + notify,
            "tracked_releases": releases,
            "upcoming_week": len(_query_upcoming("week")),
            "upcoming_month": len(_query_upcoming("month")),
        }
    )


@bp.route("/api/artists")
def api_artists():
    """List artists with optional search/filter/pagination.

    Query params: q, subscription (none|subscribed|notify|following),
    limit, offset, sort (name|tracks|recent), fields (a comma list of
    columns, for callers that only need a few of them).

    With page=N it answers one page of the Artists page instead (see
    _artists_page).
    """
    if request.args.get("page") is not None:
        return _artists_page()
    q = (request.args.get("q") or "").strip().lower()
    subscription = request.args.get("subscription") or ""
    sort = request.args.get("sort") or "name"
    # 'ignored': "0" (default, hide ignored), "1" (only ignored), "all" (both).
    ignored = request.args.get("ignored", "0")
    try:
        limit = min(int(request.args.get("limit", 5000)), 10000)
    except ValueError:
        limit = 5000
    try:
        offset = int(request.args.get("offset", 0))
    except ValueError:
        offset = 0

    where = []
    params = []
    if q:
        where.append("LOWER(name) LIKE ?")
        params.append(f"%{q}%")
    if subscription == "following":
        where.append("subscription IN ('subscribed', 'notify')")
    elif subscription in VALID_STATES:
        where.append("subscription = ?")
        params.append(subscription)
    if ignored == "1":
        where.append("ignored = 1")
    elif ignored != "all":
        where.append("ignored = 0")

    order = {
        "tracks": "track_count DESC, sort_name",
        "recent": "last_checked DESC, sort_name",
        "name": "sort_name",
    }.get(sort, "sort_name")

    sql = f"SELECT {_list_columns(request.args.get('fields'))} FROM artists"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY {order} LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    conn = db.get_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
        count_sql = "SELECT COUNT(*) c FROM artists"
        if where:
            count_sql += " WHERE " + " AND ".join(where)
        total = conn.execute(count_sql, params[:-2]).fetchone()["c"]
    finally:
        conn.close()

    return jsonify(
        {
            "total": total,
            "count": len(rows),
            "artists": [_row_to_dict(r) for r in rows],
        }
    )


def _list_columns(fields):
    """The list columns, or just the asked-for ones among them (id always)."""
    if not fields:
        return ARTIST_LIST_COLUMNS
    allowed = [c.strip() for c in ARTIST_LIST_COLUMNS.split(",")]
    wanted = {f.strip() for f in fields.split(",")} | {"id"}
    return ", ".join(c for c in allowed if c in wanted)


_TYPES = ("album", "ep", "single")


def _monitors(a, kind):
    return kind in (a["monitor_types"] or "").split(",")


def _missing(a, kind):
    """Releases of *kind* the library lacks, or None while it isn't known
    (not monitored, or owned/total not counted yet)."""
    owned, total = a[f"owned_{kind}s"], a[f"disc_{kind}s"]
    if not _monitors(a, kind) or owned is None or total is None:
        return None
    return total - owned


def _has_missing(a):
    return any((_missing(a, k) or 0) > 0 for k in _TYPES)


# The Artists page sorted names in the browser (localeCompare) before it was
# paged here; this follows the same order (ICU's root collation) closely
# enough to give the same list: punctuation and symbols before digits before
# letters, in ICU's order; accents and case only break ties; and the few
# letters Unicode won't decompose (ø, ð, æ, ...) read as their base letters.
_COLLATION = " _-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$0123456789abcdefghijklmnopqrstuvwxyz"
_WEIGHT = {c: i for i, c in enumerate(_COLLATION)}
_FOLD = str.maketrans({
    "ø": "o", "ð": "d", "đ": "d", "ł": "l", "ı": "i", "æ": "ae", "œ": "oe", "ß": "ss", "þ": "th",
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
})


def _char_weight(c):
    if c in _WEIGHT:
        return (_WEIGHT[c], 0)
    if c.isalpha():
        return (len(_COLLATION), ord(c))  # other scripts: after Latin
    digit = unicodedata.digit(c, None)
    if digit is not None:
        return (_WEIGHT["0"] + digit, 0)
    return (_WEIGHT["$"], ord(c))  # other symbols: with the symbols


def _name_key(a):
    name = a["sort_name"] or ""
    folded = unicodedata.normalize("NFKD", name.casefold().translate(_FOLD))
    base = "".join(c for c in folded if not unicodedata.combining(c))
    return ([_char_weight(c) for c in base], name)


def _artists_page():
    """One page of the Artists page, filtered and sorted here.

    Params: page (from 0), size (a number or "all"), q (part of the name),
    subscription (as above), has_missing=1, sort (name|recent), and col
    (albums|eps|singles) + dir (asc|desc) for a column header's sort, which
    orders by how many are missing, unknown counts last, ties in *sort*
    order.

    Returns {total, count, page, artists, ids}: ids is every matching
    artist, in order, so "select all" can reach past this page.
    """
    args = request.args
    q = (args.get("q") or "").strip().lower()
    subscription = args.get("subscription") or ""
    where = ["ignored = 0"]
    params = []
    if subscription == "following":
        where.append("subscription IN ('subscribed', 'notify')")
    elif subscription in VALID_STATES:
        where.append("subscription = ?")
        params.append(subscription)
    conn = db.get_connection()
    try:
        rows = conn.execute(
            f"SELECT {ARTIST_LIST_COLUMNS} FROM artists WHERE {' AND '.join(where)}", params,
        ).fetchall()
    finally:
        conn.close()
    if q:
        rows = [r for r in rows if q in (r["name"] or "").lower()]
    if args.get("has_missing") == "1":
        rows = [r for r in rows if _has_missing(r)]
    rows.sort(key=_name_key)
    if args.get("sort") == "recent":
        rows.sort(key=lambda r: r["last_checked"] or "", reverse=True)
    col = {"albums": "album", "eps": "ep", "singles": "single"}.get(args.get("col") or "")
    if col:
        desc = args.get("dir") != "asc"
        known = [r for r in rows if _missing(r, col) is not None]
        unknown = [r for r in rows if _missing(r, col) is None]
        known.sort(key=lambda r: _missing(r, col), reverse=desc)
        rows = known + unknown
    total = len(rows)
    size_arg = args.get("size") or "50"
    try:
        size = total or 1 if size_arg == "all" else max(1, min(int(size_arg), 1000))
    except ValueError:
        size = 50
    try:
        page = max(0, int(args.get("page") or 0))
    except ValueError:
        page = 0
    # Past the end (the list shrank under a filter): the last page.
    page = min(page, max(0, (total - 1) // size))
    shown = rows[page * size:(page + 1) * size]
    return jsonify({
        "total": total,
        "count": len(shown),
        "page": page,
        "artists": [_row_to_dict(r) for r in shown],
        "ids": [r["id"] for r in rows],
    })


@bp.route("/api/artists/<int:artist_id>")
def api_artist(artist_id):
    conn = db.get_connection()
    try:
        artist = conn.execute(
            "SELECT * FROM artists WHERE id = ?", (artist_id,)
        ).fetchone()
        if artist is None:
            abort(404)
        releases = conn.execute(
            "SELECT * FROM releases WHERE artist_id = ? ORDER BY release_date DESC",
            (artist_id,),
        ).fetchall()
    finally:
        conn.close()
    data = _row_to_dict(artist)
    # Strip Last.fm's trailing "Read more" link from bios stored before that
    # fix. Only Last.fm's carry markup; a plain-text bio (Wikipedia) is left alone.
    if "<" in (data.get("bio") or ""):
        data["bio"] = lastfm.clean_bio(data.get("bio"))
    data["releases"] = [_row_to_dict(r) for r in releases]
    # Listener count comes from the cached plugin answer only: no network here.
    try:
        info = metadata.artist_info(data["name"], artist_id=artist_id,
                                    cached_only=True)
        data["listeners"] = info.get("listeners")
    except Exception:  # noqa: BLE001 - a missing count never breaks the page
        caught("a missing count never breaks the page", expected=True)
        data["listeners"] = None
    return jsonify(data)


def _purge_on_unfollow(artist_ids):
    """When enabled, drop cached data for artists that were just unfollowed."""
    if (db.get_setting("purge_cache_on_unfollow") or "true") == "false":
        return
    for aid in artist_ids:
        try:
            maintenance.purge_artist(aid)
        except Exception:  # noqa: BLE001 - cleanup must never break the request
            caught("cleanup must never break the request", expected=True)
            pass


@bp.route("/api/artists/<int:artist_id>/subscription", methods=["POST"])
def api_set_subscription(artist_id):
    payload = request.get_json(silent=True) or {}
    state = payload.get("state") or request.form.get("state")
    if state not in VALID_STATES:
        return jsonify({"error": "invalid state"}), 400

    with db._write_lock:
        conn = db.get_connection()
        try:
            # Following un-ignores: an artist can't be both in your library and
            # hidden from it, and suggestions you open arrive ignored.
            cur = conn.execute(
                "UPDATE artists SET subscription = ?, "
                "ignored = CASE WHEN ? = 'none' THEN ignored ELSE 0 END "
                "WHERE id = ?",
                (state, state, artist_id),
            )
            conn.commit()
        finally:
            conn.close()
        if cur.rowcount == 0:
            return jsonify({"error": "artist not found"}), 404

    if state != "none":
        gaps.invalidate()  # following un-ignores

    # Newly following an artist? Kick off a metadata fetch in the background.
    if state in ("subscribed", "notify"):
        tracker.enqueue_artist(artist_id)
    elif state == "none":
        _purge_on_unfollow([artist_id])

    return jsonify({"id": artist_id, "subscription": state})


@bp.route("/api/artists/<int:artist_id>/monitor-types", methods=["POST"])
def api_set_monitor_types(artist_id):
    """Set which release types to watch for an artist.

    Body: {"types": ["album", "ep", "single"]} (any subset, including none).
    Releases of types no longer monitored are dropped, then a refresh is queued.
    """
    payload = request.get_json(silent=True) or {}
    types = payload.get("types")
    if types is None:
        types = request.form.getlist("types")
    # Allow an empty selection here (unlike new-artist defaults) so the user can
    # turn off monitoring entirely for an artist.
    kept = db.clean_types(types)
    monitor_types = ",".join(kept)

    with db._write_lock:
        conn = db.get_connection()
        try:
            cur = conn.execute(
                "UPDATE artists SET monitor_types = ? WHERE id = ?",
                (monitor_types, artist_id),
            )
            if cur.rowcount:
                # Drop stored releases whose type is no longer monitored.
                db.remember_notified(conn, artist_id)
                labels = [t.capitalize() if t != "ep" else "EP" for t in kept]
                if labels:
                    placeholders = ",".join("?" for _ in labels)
                    conn.execute(
                        f"DELETE FROM releases WHERE artist_id = ? "
                        f"AND primary_type NOT IN ({placeholders})",
                        [artist_id, *labels],
                    )
                else:
                    conn.execute("DELETE FROM releases WHERE artist_id = ?", (artist_id,))
            conn.commit()
        finally:
            conn.close()
        if cur.rowcount == 0:
            return jsonify({"error": "artist not found"}), 404

    gaps.invalidate()
    tracker.enqueue_artist(artist_id)
    return jsonify({"id": artist_id, "monitor_types": kept})


@bp.route("/api/artists/<int:artist_id>/mbid", methods=["POST"])
def api_set_mbid(artist_id):
    """Match an existing library artist to a MusicBrainz artist URL/ID.

    Body: {"link": "https://musicbrainz.org/artist/<mbid>"}. Sets the artist's
    MBID, clears stale stored releases, and queues a refresh with the new id.
    """
    payload = request.get_json(silent=True) or {}
    link = payload.get("link") or payload.get("mbid") or ""
    mbid = musicbrainz.extract_mbid(link)
    if not mbid:
        return jsonify({"error": "no MusicBrainz artist id found in that link"}), 400

    try:
        info = musicbrainz.lookup_artist(mbid)
    except ratelimit.Throttled:
        raise  # main answers these: busy, try again in N seconds
    except requests.RequestException:
        caught("MusicBrainz did not answer", expected=True)
        return jsonify({"error": "MusicBrainz is not answering, try again"}), 503
    if not info:
        return jsonify({"error": "artist not found on MusicBrainz"}), 404

    with db._write_lock:
        conn = db.get_connection()
        try:
            cur = conn.execute(
                "UPDATE artists SET mbid = ? WHERE id = ?", (mbid, artist_id)
            )
            # Drop releases gathered under the old identity so they re-fetch.
            db.remember_notified(conn, artist_id)
            conn.execute("DELETE FROM releases WHERE artist_id = ?", (artist_id,))
            conn.commit()
        finally:
            conn.close()
        if cur.rowcount == 0:
            return jsonify({"error": "artist not found"}), 404

    tracker.enqueue_artist(artist_id)
    return jsonify({"id": artist_id, "mbid": mbid, "matched_name": info["name"]})


def _artist_ids(payload):
    """The ids a bulk action was given, as ints, or None when malformed."""
    ids = payload.get("ids")
    if not isinstance(ids, list) or not ids:
        return None
    out = []
    for value in ids:
        try:
            out.append(int(value))
        except (TypeError, ValueError):
            return None
    return out


@bp.route("/api/artists/refresh", methods=["POST"])
def api_refresh_artists():
    """Queue a metadata refresh for the artists named. Body: {"ids": [...]}.

    The same work the per-artist Refresh does, for a selection: each one is
    queued and the worker gets through them at its own pace.
    """
    ids = _artist_ids(request.get_json(silent=True) or {})
    if ids is None:
        return jsonify({"error": "ids must be a non-empty list of artist ids"}), 400
    queued = [aid for aid in ids if tracker.enqueue_artist(aid) is not False]
    return jsonify({"queued": len(queued), "ids": queued})


@bp.route("/api/artists/scan", methods=["POST"])
def api_scan_artists():
    """Rescan what the libraries hold for the artists named.

    Body: {"ids": [...]}. Runs inline, one after another: each is scoped to
    that artist's own folders, so a handful is quick.
    """
    ids = _artist_ids(request.get_json(silent=True) or {})
    if ids is None:
        return jsonify({"error": "ids must be a non-empty list of artist ids"}), 400
    done, failed = [], []
    for aid in ids:
        try:
            summary = scanner.scan_artist(aid)
        except Exception as exc:  # noqa: BLE001 - one bad artist isn't the run
            caught("one bad artist isn't the run")
            summary = {"error": str(exc)}
        (failed if summary.get("error") else done).append(aid)
    return jsonify({"scanned": len(done), "failed": len(failed)})


@bp.route("/api/artists/<int:artist_id>/scan", methods=["POST"])
def api_scan_artist(artist_id):
    """Fast rescan of one artist: walk only their known/matching folders, then
    update track count + owned albums. Runs inline (scoped, so quick)."""
    summary = scanner.scan_artist(artist_id)
    if summary.get("error"):
        return jsonify(summary), 404
    return jsonify(summary)


@bp.route("/api/artists/subscriptions", methods=["POST"])
def api_bulk_subscription():
    """Bulk set subscription state for many artists at once.

    Body: {"ids": [..], "state": "subscribed"}.
    """
    payload = request.get_json(silent=True) or {}
    ids = payload.get("ids") or []
    state = payload.get("state")
    if state not in VALID_STATES:
        return jsonify({"error": "invalid state"}), 400
    ids = [int(i) for i in ids if str(i).isdigit()]
    if not ids:
        return jsonify({"error": "no ids"}), 400

    placeholders = ",".join("?" for _ in ids)
    with db._write_lock:
        conn = db.get_connection()
        try:
            # What each was before, so the page's Undo can put it back even
            # for artists that aren't on the page it has loaded.
            previous = {r["id"]: r["subscription"] for r in conn.execute(
                f"SELECT id, subscription FROM artists WHERE id IN ({placeholders})", ids)}
            conn.execute(
                f"UPDATE artists SET subscription = ?, "
                f"ignored = CASE WHEN ? = 'none' THEN ignored ELSE 0 END "
                f"WHERE id IN ({placeholders})",
                [state, state, *ids],
            )
            conn.commit()
        finally:
            conn.close()

    if state != "none":
        gaps.invalidate()  # following un-ignores

    if state in ("subscribed", "notify"):
        for artist_id in ids:
            tracker.enqueue_artist(artist_id)
    elif state == "none":
        _purge_on_unfollow(ids)

    return jsonify({"updated": len(ids), "state": state, "previous": previous})


@bp.route("/api/artists/<int:artist_id>/ignore", methods=["POST"])
def api_set_ignore(artist_id):
    """Hide or unhide an artist from the main library list.

    Body: {"ignored": true|false}. Ignored artists move to the Ignored area and
    no longer appear in the default Artists listing.
    """
    payload = request.get_json(silent=True) or {}
    ignored = 1 if payload.get("ignored", True) else 0

    with db._write_lock:
        conn = db.get_connection()
        try:
            cur = conn.execute(
                "UPDATE artists SET ignored = ? WHERE id = ?", (ignored, artist_id)
            )
            conn.commit()
        finally:
            conn.close()
        if cur.rowcount == 0:
            return jsonify({"error": "artist not found"}), 404

    gaps.invalidate()
    return jsonify({"id": artist_id, "ignored": bool(ignored)})


@bp.route("/api/artists/ignore", methods=["POST"])
def api_bulk_ignore():
    """Bulk hide/unhide artists. Body: {"ids": [..], "ignored": true|false}."""
    payload = request.get_json(silent=True) or {}
    ids = [int(i) for i in (payload.get("ids") or []) if str(i).isdigit()]
    ignored = 1 if payload.get("ignored", True) else 0
    if not ids:
        return jsonify({"error": "no ids"}), 400

    placeholders = ",".join("?" for _ in ids)
    with db._write_lock:
        conn = db.get_connection()
        try:
            conn.execute(
                f"UPDATE artists SET ignored = ? WHERE id IN ({placeholders})",
                [ignored, *ids],
            )
            conn.commit()
        finally:
            conn.close()
    gaps.invalidate()
    return jsonify({"updated": len(ids), "ignored": bool(ignored)})


@bp.route("/api/ignored")
def api_ignored():
    conn = db.get_connection()
    try:
        rows = conn.execute(
            f"SELECT {ARTIST_LIST_COLUMNS} FROM artists WHERE ignored = 1 "
            "ORDER BY sort_name"
        ).fetchall()
    finally:
        conn.close()
    return jsonify({"artists": [_row_to_dict(r) for r in rows]})


@bp.route("/api/subscriptions")
def api_subscriptions():
    conn = db.get_connection()
    try:
        # Only what the Following table renders: it shows the artist, their
        # art, their subscription and the next release joined in below. The
        # full artist row is 254KB of JSON for a 2400-artist library.
        rows = conn.execute(
            "SELECT id, name, image_url, subscription FROM artists "
            "WHERE subscription IN ('subscribed', 'notify') ORDER BY sort_name"
        ).fetchall()
    finally:
        conn.close()
    return jsonify({"artists": [_row_to_dict(r) for r in rows]})


@bp.route("/api/artists/<int:artist_id>/refresh", methods=["POST"])
def api_refresh_artist(artist_id):
    tracker.enqueue_artist(artist_id)
    return jsonify({"started": True, "id": artist_id})
