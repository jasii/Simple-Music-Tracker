"""Cache maintenance: measure and purge data left behind by unfollowed artists.

Unfollowing keeps an artist's cached data on purpose. Over time that adds up -
discography/album JSON in the DB plus the album-art image files on disk. This
module reports how much of that is "stale" (not tied to a currently-followed
artist) and can purge it to reclaim space.

Stale = anything keyed to an artist whose subscription is not 'subscribed' or
'notify': their discography cache, album-detail caches and tracked releases.
Artwork is stale only when nothing shows it any more (see _kept_art_keys) and
the file is over a week old.
"""

import json
import os
import threading
import time

from . import artwork, db, musicbrainz
from .log import caught

_FOLLOWED = "('subscribed', 'notify')"

# Measuring the caches means reading every json_cache payload length (tens of
# MB) and stat-ing every artwork file, which took ~240ms. The numbers only
# move when something is cached or purged, so a short memo keeps the settings
# page snappy without showing anything meaningfully out of date.
_STATS_TTL = 60.0
_stats_cache = {"at": 0.0, "value": None}
_stats_lock = threading.Lock()

# A cover this new may belong to something not stored yet.
_ART_MIN_AGE = 7 * 86400
# Finding the orphans reads every cached list, so not on each unfollow.
_ART_CLEAN_EVERY = 3600
_art_cleaned_at = None
_art_lock = threading.Lock()

# Every name a cached list or record files a picture under.
_IMAGE_FIELDS = ("image", "image_url", "thumb", "cover", "images")


def invalidate_cache_stats():
    with _stats_lock:
        _stats_cache["value"] = None


def _followed_keys(conn):
    """Artists whose cached data is worth keeping.

    Followed artists, plus ignored ones: an ignored artist is one you parked
    deliberately or opened from a suggestion, and the whole point of keeping
    the row is that their page comes back instantly. Unfollowing without
    ignoring is still what marks data as stale.
    """
    rows = conn.execute(
        f"SELECT sort_name, mbid FROM artists "
        f"WHERE subscription IN {_FOLLOWED} OR ignored = 1"
    ).fetchall()
    names = {r["sort_name"] for r in rows}
    mbids = {r["mbid"] for r in rows if r["mbid"]}
    return names, mbids


def _json_is_stale(key, names, mbids):
    """Is this json_cache row tied to an artist that's no longer followed?"""
    if key.startswith("disco:"):
        return key[len("disco:"):] not in mbids
    if key.startswith("album:"):
        artist = key[len("album:"):].split("|", 1)[0]
        return artist not in names
    return False  # unknown cache types are left alone


def _image_urls(data, urls):
    """Collect the picture URLs anywhere inside a cached JSON value."""
    if isinstance(data, list):
        for item in data:
            _image_urls(item, urls)
    elif isinstance(data, dict):
        for key, value in data.items():
            if key in _IMAGE_FIELDS:
                for url in value if isinstance(value, list) else [value]:
                    if isinstance(url, str) and url:
                        urls.add(url)
            _image_urls(value, urls)


def _owns_music(conn, artist_id):
    return conn.execute(
        "SELECT 1 FROM owned_albums WHERE artist_id = ? UNION ALL "
        "SELECT 1 FROM artist_library_stats WHERE artist_id = ? AND track_count > 0",
        (artist_id, artist_id)).fetchone() is not None


def _kept_art_keys(conn):
    """sha1 keys of artwork something can still show: followed, ignored and
    library artists, tracked releases, Wanted, Missing and Discover."""
    names, mbids = _followed_keys(conn)
    urls = set()
    for r in conn.execute(
        "SELECT sort_name, mbid, image_url FROM artists a "
        f"WHERE subscription IN {_FOLLOWED} OR ignored = 1 OR track_count > 0 "
        "OR EXISTS (SELECT 1 FROM owned_albums o WHERE o.artist_id = a.id) "
        "OR EXISTS (SELECT 1 FROM releases r WHERE r.artist_id = a.id) "
        "OR EXISTS (SELECT 1 FROM wishlist w WHERE lower(w.artist) = a.sort_name)"
    ):
        names.add(r["sort_name"])
        mbids.add(r["mbid"])
        urls.add(r["image_url"])
    for sql in ("SELECT image_url FROM releases", "SELECT image FROM wishlist"):
        urls.update(r[0] for r in conn.execute(sql))
    # Covers that aren't stored anywhere: the address comes from the mbid.
    covers = {r[0] for r in conn.execute(
        "SELECT rg_mbid FROM owned_albums UNION SELECT mbid FROM library_gaps "
        "UNION SELECT mbid FROM wishlist")}

    has_picture = " OR ".join(f"instr(payload, '\"{f}') > 0" for f in _IMAGE_FIELDS)
    for r in conn.execute("SELECT cache_key, payload FROM json_cache "
                          f"WHERE cache_key >= 'disco:' AND cache_key < 'disco;' OR {has_picture}"):
        if _json_is_stale(r["cache_key"], names, mbids):
            continue
        try:
            data = json.loads(r["payload"])
        except (TypeError, ValueError):
            continue
        _image_urls(data, urls)
        if r["cache_key"].startswith("disco:") and isinstance(data, list):
            covers.update(it.get("mbid") for it in data if isinstance(it, dict))
    for table in ("discover_cache", "discover_history"):
        for r in conn.execute(f"SELECT payload FROM {table}"):
            try:
                _image_urls(json.loads(r["payload"]), urls)
            except (TypeError, ValueError):
                continue

    urls.update(musicbrainz.cover_art_url(m) for m in covers if m)
    return {artwork._key(u) for u in urls if u}


def _orphan_files(conn):
    """(path, size) of each artwork file nothing shows and that isn't new."""
    kept = _kept_art_keys(conn)
    cutoff = time.time() - _ART_MIN_AGE
    out = []
    for name, path, size in _art_files():
        try:
            if name not in kept and os.path.getmtime(path) < cutoff:
                out.append((path, size))
        except OSError:
            continue
    return out


def _remove_files(files):
    """Returns (files removed, bytes freed)."""
    removed = freed = 0
    for path, size in files:
        try:
            os.remove(path)
        except OSError:
            continue
        removed += 1
        freed += size
    return removed, freed


def clean_art():
    """Delete orphaned artwork. Returns bytes freed."""
    conn = db.get_connection()
    try:
        files = _orphan_files(conn)
    finally:
        conn.close()
    freed = _remove_files(files)[1]
    invalidate_cache_stats()
    return freed


def prune_art():
    """Delete the least recently used images past art_cache_max_mb (0 = no
    limit), never one something still shows or a new one. Returns bytes freed.
    """
    try:
        limit = int(float(db.get_setting("art_cache_max_mb"))) * 1024 * 1024
    except (TypeError, ValueError):
        limit = 2048 * 1024 * 1024
    if limit <= 0:
        return 0
    files = list(_art_files())
    excess = sum(size for _name, _path, size in files) - limit
    if excess <= 0:
        return 0
    conn = db.get_connection()
    try:
        orphans = _orphan_files(conn)
    finally:
        conn.close()

    def last_used(item):
        try:
            stat = os.stat(item[0])
        except OSError:
            return 0
        return max(stat.st_atime, stat.st_mtime)

    doomed = []
    for path, size in sorted(orphans, key=last_used):
        if excess <= 0:
            break
        doomed.append((path, size))
        excess -= size
    freed = _remove_files(doomed)[1]
    invalidate_cache_stats()
    return freed


def request_art_cleanup():
    """Run clean_art in the background, at most once an hour."""
    global _art_cleaned_at
    with _art_lock:
        now = time.monotonic()
        if _art_cleaned_at is not None and now - _art_cleaned_at < _ART_CLEAN_EVERY:
            return False
        _art_cleaned_at = now

    def run():
        try:
            clean_art()
        except Exception:  # noqa: BLE001 - never kill the thread
            caught("artwork cleanup failed")

    threading.Thread(target=run, daemon=True, name="art-clean").start()
    return True


def _art_files():
    """Yield (key, path, size) for each cached artwork file.

    Negative-cache markers (key + '.miss') are reported under their image's
    key, so a marker survives purges exactly as long as its URL is referenced.
    """
    d = artwork.art_dir()
    for name in os.listdir(d):
        if name.endswith(".part"):
            continue
        path = os.path.join(d, name)
        try:
            if os.path.isfile(path):
                yield name.removesuffix(".miss"), path, os.path.getsize(path)
        except OSError:
            continue


def cache_stats(max_age=_STATS_TTL):
    """Return cache sizes split into kept vs. stale (bytes), memoised briefly."""
    with _stats_lock:
        value = _stats_cache["value"]
        if value is not None and (time.time() - _stats_cache["at"]) < max_age:
            return value
    value = _measure_cache()
    with _stats_lock:
        _stats_cache.update(at=time.time(), value=value)
    return value


def _measure_cache():
    conn = db.get_connection()
    try:
        names, mbids = _followed_keys(conn)
        json_total = json_stale = 0
        stale_keys = []
        for r in conn.execute("SELECT cache_key, LENGTH(payload) AS n FROM json_cache"):
            n = r["n"] or 0
            json_total += n
            if _json_is_stale(r["cache_key"], names, mbids):
                json_stale += n
                stale_keys.append(r["cache_key"])
        art_total = sum(size for _name, _path, size in _art_files())
        orphans = _orphan_files(conn)
        art_stale = sum(size for _path, size in orphans)
        art_stale_files = len(orphans)
    finally:
        conn.close()

    return {
        "total_bytes": json_total + art_total,
        "stale_bytes": json_stale + art_stale,
        "json_total_bytes": json_total,
        "json_stale_bytes": json_stale,
        "art_total_bytes": art_total,
        "art_stale_bytes": art_stale,
        "stale_json_entries": len(stale_keys),
        "stale_art_files": art_stale_files,
    }


def purge_artist(artist_id):
    """Delete one artist's cached data. Returns bytes freed. Artwork nothing
    shows any more is cleared up in the background.

    Used to auto-clean right after an unfollow. The artist must already be
    unfollowed so their data counts as stale.
    """
    conn = db.get_connection()
    try:
        a = conn.execute(
            "SELECT mbid, sort_name FROM artists WHERE id = ?", (artist_id,)
        ).fetchone()
        if a is None:
            return {"freed_bytes": 0}
        mbid, sort_name = a["mbid"], a["sort_name"]
        keys = []
        json_freed = 0
        # A library artist's cached discography is what their covers hang off.
        cached = [] if _owns_music(conn, artist_id) else conn.execute(
            "SELECT cache_key, LENGTH(payload) AS n FROM json_cache").fetchall()
        for r in cached:
            k = r["cache_key"]
            if (mbid and k == "disco:" + mbid) or (
                k.startswith("album:") and k[len("album:"):].split("|", 1)[0] == (sort_name or "")
            ):
                keys.append(k)
                json_freed += r["n"] or 0
    finally:
        conn.close()

    with db._write_lock:
        conn = db.get_connection()
        try:
            for key in keys:
                conn.execute("DELETE FROM json_cache WHERE cache_key = ?", (key,))
            conn.execute("DELETE FROM releases WHERE artist_id = ?", (artist_id,))
            conn.commit()
        finally:
            conn.close()

    invalidate_cache_stats()
    request_art_cleanup()
    return {"freed_bytes": json_freed}


def purge_stale():
    """Delete stale caches/releases/artwork. Returns counts and bytes freed."""
    conn = db.get_connection()
    try:
        names, mbids = _followed_keys(conn)
        stale_keys = []
        json_freed = 0
        for r in conn.execute("SELECT cache_key, LENGTH(payload) AS n FROM json_cache"):
            if _json_is_stale(r["cache_key"], names, mbids):
                stale_keys.append(r["cache_key"])
                json_freed += r["n"] or 0
        stale_files = _orphan_files(conn)
    finally:
        conn.close()

    art_removed, art_freed = _remove_files(stale_files)

    with db._write_lock:
        conn = db.get_connection()
        try:
            for key in stale_keys:
                conn.execute("DELETE FROM json_cache WHERE cache_key = ?", (key,))
            cur = conn.execute(
                "DELETE FROM releases WHERE artist_id IN "
                f"(SELECT id FROM artists WHERE subscription NOT IN {_FOLLOWED})"
            )
            releases_removed = cur.rowcount
            conn.commit()
        finally:
            conn.close()

    invalidate_cache_stats()
    return {
        "freed_bytes": json_freed + art_freed,
        "json_entries_removed": len(stale_keys),
        "art_files_removed": art_removed,
        "releases_removed": releases_removed,
    }
