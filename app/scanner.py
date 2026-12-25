"""Scan a music directory and build the list of artists.

Reads tags from audio files using mutagen. Only local filesystem work happens
here -- no network calls -- so scanning a large library stays fast.

Two modes:
- full  : read every audio file, (re)compute artist track counts, and remove
          albums whose files are gone.
- quick : only read files that are new, or whose size or modification time
          differ from last time, so adding a few albums syncs almost instantly
          instead of re-reading the whole library.

In both modes artists are written to the database in batches *during* the walk
(not only at the end), so they appear in the UI -- and can be subscribed to --
while the scan is still running.
"""

import os
import re
import threading
import time

from mutagen import File as MutagenFile

from . import db, gaps, names, scans
from .log import caught

AUDIO_EXTENSIONS = {
    ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus",
    ".wma", ".wav", ".aiff", ".aif", ".ape", ".mpc",
}

# Tag keys grouped so the album artist is preferred over the track artist.
# (_first_tag_value also tries lower/upper-case variants of each key.)
_ALBUM_ARTIST_TAGS = ["albumartist", "album artist", "aART", "TPE2"]
_TRACK_ARTIST_TAGS = ["artist", "TPE1", "\xa9ART"]
_MBID_TAGS = [
    "musicbrainz_albumartistid",
    "musicbrainz_artistid",
    "MusicBrainz Album Artist Id",
    "MusicBrainz Artist Id",
]
_ALBUM_TAGS = ["album", "TALB", "\xa9alb"]
# Release-group id ties an owned album to a row in the artist's MusicBrainz
# discography; Picard-tagged libraries usually have it.
_RG_MBID_TAGS = ["musicbrainz_releasegroupid", "MusicBrainz Release Group Id"]

# Flush newly discovered artists to the database this often (in audio files
# processed) so they show up in the UI promptly during a long scan.
FLUSH_EVERY_FILES = 300

# Module level state so the UI can poll progress of an in-flight scan.
_scan_lock = threading.Lock()
_scan_state = {
    "running": False,
    "mode": "full",
    "files_seen": 0,
    "artists_found": 0,
    "message": "",
}


def get_scan_state():
    with _scan_lock:
        return dict(_scan_state)


def _set_scan_state(**kwargs):
    with _scan_lock:
        _scan_state.update(kwargs)


def _first_tag_value(tags, keys):
    if not tags:
        return None
    for key in keys:
        # mutagen tag objects behave like dicts but key casing differs by format.
        for candidate in (key, key.lower(), key.upper()):
            try:
                if candidate in tags:
                    value = tags[candidate]
                    if isinstance(value, list):
                        value = value[0] if value else None
                    if value:
                        return str(value).strip()
            except (KeyError, TypeError):
                continue
    return None


def _quality(path, audio):
    """A quality label for one audio file ('FLAC', 'MP3 320', ...), or None.

    Shown wherever an owned album's quality is: what matters is lossless vs
    lossy and, for MP3, roughly which encoder preset -- VBR bitrates map to the
    V-preset they land nearest.
    """
    ext = os.path.splitext(path)[1].lower()
    info = getattr(audio, "info", None)
    bitrate = int(getattr(info, "bitrate", 0) or 0) // 1000
    if ext == ".flac":
        return "FLAC 24bit" if getattr(info, "bits_per_sample", 16) > 16 else "FLAC"
    if ext in (".wav", ".aiff", ".aif"):
        return "WAV"
    if ext == ".ape":
        return "APE"
    if ext == ".mp3":
        mode = getattr(info, "bitrate_mode", None)
        vbr = mode is not None and getattr(mode, "name", "") in ("VBR", "ABR")
        if not vbr:
            return f"MP3 {bitrate}" if bitrate else "MP3"
        if bitrate >= 220:
            return "MP3 V0"
        if bitrate >= 170:
            return "MP3 V2"
        return "MP3"
    if ext in (".m4a", ".aac"):
        # Apple Lossless rides in the same container as AAC.
        codec = (getattr(info, "codec", "") or "").lower()
        return "ALAC" if "alac" in codec else "AAC"
    if ext == ".opus":
        return "Opus"
    if ext == ".ogg":
        return "Vorbis"
    return None


def _extract(path, prefer_album=True):
    """Return (artist_name, mbid, album, rg_mbid, quality) for an audio file.

    When *prefer_album* the album-artist tag is used and the track artist is
    only a fallback (so e.g. compilations stay under one album artist); set it
    False to prefer the per-track artist instead.
    """
    try:
        audio = MutagenFile(path, easy=True)
    except Exception:
        caught("failed", expected=True)
        audio = None
    if audio is None:
        try:
            audio = MutagenFile(path)
        except Exception:
            caught("failed", expected=True)
            return None, None, None, None, None
    if audio is None:
        return None, None, None, None, None

    tags = getattr(audio, "tags", None) or audio
    album_artist = _first_tag_value(tags, _ALBUM_ARTIST_TAGS)
    track_artist = _first_tag_value(tags, _TRACK_ARTIST_TAGS)
    if prefer_album:
        name = album_artist or track_artist
    else:
        name = track_artist or album_artist
    mbid = _first_tag_value(tags, _MBID_TAGS)
    album = _first_tag_value(tags, _ALBUM_TAGS)
    rg_mbid = _first_tag_value(tags, _RG_MBID_TAGS)
    return name, mbid, album, rg_mbid, _quality(path, audio)


class _TooFew(Exception):
    """Internal: nothing was removed because too much seemed to be gone."""


TOO_FEW_MESSAGE = (
    "Found far fewer albums than last time, so nothing was removed. Check that "
    "the music folder is mounted, then run a full scan again."
)
# The more-than-half guard only applies above this many stored albums: in a
# small library removing most of it is an ordinary thing to do.
_GUARD_MIN_ALBUMS = 20

# Id of the full scan in progress. Every row written while it runs is stamped
# with it, including by a per-artist rescan, so the clean-up leaves it alone.
_full_scan_id = None


def _artist_id(conn, name, mbid):
    """The artist's row id, creating the row (open connection, lock held)."""
    sort_name = name.lower()
    existing = db.find_artist_id(conn, name)
    if existing is not None:
        # A merged spelling must not rename the artist it went into.
        conn.execute(
            "UPDATE artists SET name = CASE WHEN sort_name = ? THEN ? ELSE name END, "
            "mbid = COALESCE(mbid, ?) WHERE id = ?",
            (sort_name, name, mbid, existing),
        )
        return existing
    cur = conn.execute(
        "INSERT INTO artists (name, sort_name, mbid, track_count) "
        "VALUES (?, ?, ?, 0)",
        (name, sort_name, mbid),
    )
    return cur.lastrowid


def _record_file(conn, path, mtime, size, artist_id, album_key):
    conn.execute(
        "INSERT INTO scanned_files (path, mtime, size, artist_id, album_key) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(path) DO UPDATE SET "
        "mtime = excluded.mtime, size = excluded.size, "
        "artist_id = excluded.artist_id, album_key = excluded.album_key",
        (path, mtime, size, artist_id, album_key),
    )


def _stamp(conn, artist_id, album_keys):
    """Mark this artist's filesystem rows as seen by the running full scan."""
    if _full_scan_id is None:
        return
    conn.execute(
        "UPDATE artist_library_stats SET scan_id = ? "
        "WHERE artist_id = ? AND source = 'filesystem'",
        (_full_scan_id, artist_id),
    )
    conn.executemany(
        "UPDATE owned_albums SET scan_id = ? "
        "WHERE artist_id = ? AND album_key = ? AND source = 'filesystem'",
        [(_full_scan_id, artist_id, key) for key in album_keys],
    )


def _combined(entries):
    """One artist's running totals, out of those of each spelling in the tags."""
    albums = {}
    for entry in entries:
        db.add_albums(albums, entry["albums"].values())
    return {"count": sum(e["count"] for e in entries), "albums": albums,
            "folders": set().union(*(e["folders"] for e in entries))}


def _flush_full(conn, batch, running, files):
    """Write the artists changed since the last flush, and the files read.

    *batch* is {sort_name: entry} holding the absolute running totals of each
    changed artist; *files* is [(path, mtime, size, sort_name, album_key)].
    *running* holds every artist seen so far: a merged spelling that didn't
    change still counts towards the one it was merged into.
    """
    with db._write_lock:
        ids = {}
        for key, entry in batch.items():
            ids[key] = _artist_id(conn, entry["name"], entry["mbid"])
        for artist_id in set(ids.values()):
            entry = _combined([running[k] for k in db.artist_sort_names(conn, artist_id)
                               if k in running])
            # Track count goes to this library's per-source stat; the artist's
            # total is the sum across sources.
            db.set_library_stat(conn, artist_id, "filesystem", entry["count"])
            db.recompute_track_count(conn, artist_id)
            # Record the albums seen for this artist as owned (filesystem source).
            for alb in entry["albums"].values():
                db.mark_owned(conn, artist_id, alb["title"], alb["rg_mbid"],
                              source="filesystem", fmt=alb["format"],
                              tracks=alb["tracks"])
            _stamp(conn, artist_id, entry["albums"])
            # Remember the folders so a per-artist rescan can target them.
            db.record_artist_folders(conn, artist_id, entry["folders"])
        for path, mtime, size, key, album_key in files:
            _record_file(conn, path, mtime, size, ids.get(key), album_key)
        conn.commit()
    batch.clear()
    files.clear()


def _flush_quick(conn, files):
    """Replace the contribution of new and changed files.

    *files* is [(path, mtime, size, tags or None)]. Counts are recounted from
    scanned_files rather than added to, so reading a file twice (a re-tag, a
    cancelled scan) can't count it twice. Rows and counts share one commit.
    """
    if not files:
        return
    with db._write_lock:
        albums = {}      # (artist_id, album_key) -> what the new files say
        retagged = set()  # pairs some file used to belong to
        artists = {}     # artist_id -> folders
        for path, mtime, size, tags in files:
            old = conn.execute(
                "SELECT artist_id, album_key FROM scanned_files WHERE path = ?",
                (path,),
            ).fetchone()
            if old and old["artist_id"] is not None:
                artists.setdefault(old["artist_id"], set())
                if old["album_key"]:
                    retagged.add((old["artist_id"], old["album_key"]))
            artist_id = album_key = None
            if tags:
                name, mbid, album, rg_mbid, quality = tags
                artist_id = _artist_id(conn, name, mbid)
                artists.setdefault(artist_id, set()).add(os.path.dirname(path))
                album_key = db.owned_album_key(album) or None
                if album_key:
                    alb = albums.setdefault(
                        (artist_id, album_key),
                        {"title": album.strip(), "rg_mbid": None, "format": None})
                    alb["rg_mbid"] = alb["rg_mbid"] or rg_mbid
                    alb["format"] = gaps.better_quality(alb["format"], quality)
            _record_file(conn, path, mtime, size, artist_id, album_key)

        for artist_id, folders in artists.items():
            # A moved file must not count at both its old and new path.
            gone = [(r["path"],) for r in conn.execute(
                "SELECT path FROM scanned_files WHERE artist_id = ?", (artist_id,))
                if not os.path.exists(r["path"])]
            conn.executemany("DELETE FROM scanned_files WHERE path = ?", gone)
            counts = {r["album_key"]: r["n"] for r in conn.execute(
                "SELECT album_key, COUNT(*) AS n FROM scanned_files "
                "WHERE artist_id = ? GROUP BY album_key", (artist_id,))}
            db.set_library_stat(conn, artist_id, "filesystem", sum(counts.values()))
            db.recompute_track_count(conn, artist_id)
            for (owner, key), alb in albums.items():
                if owner == artist_id:
                    db.mark_owned(conn, artist_id, alb["title"], alb["rg_mbid"],
                                  source="filesystem", fmt=alb["format"],
                                  tracks=counts.get(key))
            for key, n in counts.items():
                if key and (artist_id, key) not in albums:
                    conn.execute(
                        "UPDATE owned_albums SET track_count = ? WHERE artist_id = ? "
                        "AND album_key = ? AND source = 'filesystem'",
                        (n, artist_id, key))
            # Re-tagged away entirely: the old album name is no longer held.
            conn.executemany(
                "DELETE FROM owned_albums WHERE artist_id = ? AND album_key = ? "
                "AND source = 'filesystem'",
                [(owner, key) for owner, key in retagged
                 if owner == artist_id and key not in counts])
            db.record_artist_folders(conn, artist_id, folders)
        conn.commit()
    files.clear()


def _under(path, folders):
    return any(path == f or path.startswith(f.rstrip(os.sep) + os.sep) for f in folders)


def _remove_gone(conn, scan_id, seen_paths, unreadable, previous, confirmed):
    """Delete what a completed full scan no longer found.

    Artists with a folder that couldn't be read keep everything. Raises
    :class:`_TooFew` instead of removing more than half of a sizeable library.
    """
    with db._write_lock:
        protected = set()
        if unreadable:
            protected = {r["artist_id"] for r in conn.execute(
                "SELECT artist_id, folder FROM artist_folders")
                if _under(r["folder"], unreadable)}
        stale = ("source = 'filesystem' AND (scan_id IS NULL OR scan_id != ?)")
        albums = [(r["artist_id"], r["album_key"]) for r in conn.execute(
            f"SELECT artist_id, album_key FROM owned_albums WHERE {stale}", (scan_id,))
            if r["artist_id"] not in protected]
        if (not confirmed and previous > _GUARD_MIN_ALBUMS
                and len(albums) > previous / 2):
            raise _TooFew()
        conn.executemany(
            "DELETE FROM owned_albums WHERE artist_id = ? AND album_key = ? "
            "AND source = 'filesystem'", albums)
        artists = [r["artist_id"] for r in conn.execute(
            f"SELECT artist_id FROM artist_library_stats WHERE {stale}", (scan_id,))
            if r["artist_id"] not in protected]
        conn.executemany(
            "DELETE FROM artist_library_stats WHERE artist_id = ? "
            "AND source = 'filesystem'", [(a,) for a in artists])
        for artist_id in artists:
            db.recompute_track_count(conn, artist_id)
        conn.executemany(
            "DELETE FROM scanned_files WHERE path = ?",
            [(r["path"],) for r in conn.execute("SELECT path FROM scanned_files")
             if r["path"] not in seen_paths and not _under(r["path"], unreadable)])
        conn.commit()


def _readable(path):
    try:
        with open(path, "rb") as handle:
            handle.read(1)
    except OSError:
        return False
    return True


def _library_changed():
    """Quality labels and ownership just changed; drop what was built on them."""
    gaps.invalidate()
    from . import grabber  # local: grabber imports plugins, which import us
    grabber.invalidate_library_index()
    db.invalidate_joint_credits()


def scan_directory(directory, quick=False, confirm_removals=False):
    """Walk *directory*, collect artists, and upsert them into the database.

    A completed full scan also removes what is gone from disk; pass
    *confirm_removals* to let it remove more than half of the library.
    Returns a summary dict. Designed to be called from a background thread.
    """
    global _full_scan_id
    if get_scan_state().get("running"):
        return {"error": "scan already running"}

    mode = "quick" if quick else "full"
    _set_scan_state(running=True, mode=mode, files_seen=0, artists_found=0,
                    message="starting")

    conn = db.get_connection()
    log_id = None

    def finish_log(status, message, *counts):
        if log_id is None:
            return
        try:
            with db._write_lock:
                conn.rollback()
                conn.execute(
                    "UPDATE scan_log SET finished_at = datetime('now'), status = ?, "
                    "message = ? WHERE id = ?", (status, message, log_id))
                if counts:
                    conn.execute(
                        "UPDATE scan_log SET files_seen = ?, artists_found = ? "
                        "WHERE id = ?", (*counts, log_id))
                conn.commit()
        except Exception:
            caught("couldn't record the scan result")

    try:
        # Quick needs to know what each file contributed last time.
        if quick and not conn.execute("SELECT 1 FROM scanned_files LIMIT 1").fetchone():
            quick, mode = False, "full"
            _set_scan_state(mode=mode)

        with db._write_lock:
            cur = conn.execute(
                "INSERT INTO scan_log (status, message) VALUES ('running', ?)",
                (f"{mode} scan {directory}",),
            )
            log_id = cur.lastrowid
            conn.commit()

        if not directory or not os.path.isdir(directory):
            raise FileNotFoundError(f"music directory not found: {directory!r}")
        directory = os.path.abspath(directory)
        os.listdir(directory)  # an unreadable root is an error, not an empty library

        prefer_album = (db.get_setting("prefer_album_artist") or "true") != "false"

        known = {}
        if quick:
            known = {r["path"]: (r["mtime"], r["size"]) for r in conn.execute(
                "SELECT path, mtime, size FROM scanned_files")}
        else:
            _full_scan_id = time.time_ns()
        previous = conn.execute(
            "SELECT COUNT(*) FROM owned_albums WHERE source = 'filesystem'"
        ).fetchone()[0]

        running = {}     # full: absolute running totals per artist
        changed = {}     # full: the artists to write at the next flush
        pending = []     # files to record at the next flush
        unreadable = set()
        seen_paths = set()
        seen_artists = set()
        files_seen = 0
        processed = 0
        since_flush = 0

        def flush():
            if quick:
                _flush_quick(conn, pending)
            else:
                _flush_full(conn, changed, running, pending)

        def walk_error(exc):
            unreadable.add(exc.filename or directory)

        for root, _dirs, files in os.walk(directory, onerror=walk_error):
            for fname in files:
                ext = os.path.splitext(fname)[1].lower()
                if ext not in AUDIO_EXTENSIONS:
                    continue
                files_seen += 1
                path = os.path.join(root, fname)
                seen_paths.add(path)

                # Cancellation point: between files is the only safe place
                # to stop a walk that may be hundreds of thousands of them.
                scans.raise_if_stopped()

                if files_seen % 200 == 0:
                    _set_scan_state(files_seen=files_seen,
                                    artists_found=len(seen_artists),
                                    message=f"scanning {root}")

                try:
                    stat = os.stat(path)
                except FileNotFoundError:
                    continue
                except OSError:
                    unreadable.add(root)
                    continue
                # Unchanged since it was last read: skip the expensive tag
                # read, which is what makes a quick scan quick.
                if quick and known.get(path) == (stat.st_mtime, stat.st_size):
                    continue

                tags = _extract(path, prefer_album)
                name, mbid, album, rg_mbid, quality = tags
                if not name and not album and not _readable(path):
                    unreadable.add(root)
                    continue
                processed += 1
                since_flush += 1
                # "Various Artists" and friends are a compilation credit, not
                # someone to track: skipping them here is what keeps them out
                # of the library, the release feed and everything downstream.
                if not name or db.is_non_artist(name):
                    name = None
                key = name.lower() if name else None
                album_key = (db.owned_album_key(album) or None) if name else None
                if name:
                    seen_artists.add(key)

                if quick:
                    pending.append((path, stat.st_mtime, stat.st_size,
                                    tags if name else None))
                else:
                    pending.append((path, stat.st_mtime, stat.st_size, key, album_key))
                    if name:
                        entry = running.setdefault(key, {
                            "name": name, "count": 0, "mbid": None,
                            "albums": {}, "folders": set()})
                        changed[key] = entry
                        entry["count"] += 1
                        entry["folders"].add(root)
                        if mbid and not entry["mbid"]:
                            entry["mbid"] = mbid
                        if album_key:
                            alb = entry["albums"].setdefault(
                                album_key, {"title": album.strip(), "rg_mbid": None,
                                            "format": None, "tracks": 0})
                            if rg_mbid and not alb["rg_mbid"]:
                                alb["rg_mbid"] = rg_mbid
                            alb["format"] = gaps.better_quality(alb["format"], quality)
                            alb["tracks"] += 1

                if since_flush >= FLUSH_EVERY_FILES:
                    flush()
                    since_flush = 0
                    _set_scan_state(files_seen=files_seen,
                                    artists_found=len(seen_artists),
                                    message=f"scanning {root}")

        # A share that went away mid-walk must not look like deletions.
        if not os.path.isdir(directory):
            raise FileNotFoundError(f"music directory not found: {directory!r}")
        # An unmounted share looks like an empty folder. Say so rather than
        # report a good scan.
        if not quick and not seen_artists and db.library_stats("filesystem")["albums"]:
            raise db.EmptyScan()

        # Final flush of whatever is left.
        flush()

        warning = None
        if not quick and files_seen:
            try:
                _remove_gone(conn, _full_scan_id, seen_paths, unreadable,
                             previous, confirm_removals)
            except _TooFew:
                warning = TOO_FEW_MESSAGE

        finish_log("done", warning or f"{mode} scan complete",
                   files_seen, len(seen_artists))

        summary = {
            "mode": mode,
            "files_seen": files_seen,
            "processed": processed,
            "artists_found": len(seen_artists),
        }
        if warning:
            summary["warning"] = warning
        _library_changed()
        from .plugins import notifier  # local: avoids an import cycle
        notifier.notify(
            "scan_done", f"{mode.title()} scan finished",
            warning or f"{files_seen} files seen, {len(seen_artists)} artists.",
        )
        _set_scan_state(running=False, files_seen=files_seen,
                        artists_found=len(seen_artists), message=warning or "done")
        return summary

    except scans.Cancelled:
        finish_log("cancelled", "Cancelled.")
        _library_changed()  # batches written before the stop are in
        _set_scan_state(running=False, message="cancelled")
        raise
    except Exception as exc:  # noqa: BLE001 - report any failure to the UI
        caught("report any failure to the UI")
        finish_log("error", str(exc))
        _set_scan_state(running=False, message=f"error: {exc}")
        return {"error": str(exc)}
    finally:
        _full_scan_id = None
        conn.close()


def scan_in_background(directory, quick=False):
    thread = threading.Thread(
        target=scan_directory, args=(directory,), kwargs={"quick": quick}, daemon=True
    )
    thread.start()
    return thread


# --- per-artist rescan ------------------------------------------------------

def _top_dirs(paths):
    """Drop any path nested under another in the set (avoid double-walking)."""
    out = []
    for p in sorted(os.path.abspath(p) for p in paths):
        if not any(p == q or p.startswith(q + os.sep) for q in out):
            out.append(p)
    return out


# Short-lived memo of the folder shortlist per artist: resolving five tracks
# for one artist page would otherwise walk the music root five times.
_DIRS_TTL = 120
_dirs_cache = {}
_dirs_lock = threading.Lock()


def _artist_dirs(music_dir, artist_norm):
    """_matching_dirs, remembered for a couple of minutes."""
    key = (music_dir, artist_norm)
    now = time.time()
    with _dirs_lock:
        hit = _dirs_cache.get(key)
        if hit and now - hit[0] < _DIRS_TTL:
            return hit[1]
    dirs = _matching_dirs(music_dir, artist_norm)
    with _dirs_lock:
        _dirs_cache[key] = (now, dirs)
        # The app is long-lived and artists come and go; don't grow forever.
        if len(_dirs_cache) > 256:
            for stale in [k for k, v in _dirs_cache.items() if now - v[0] > _DIRS_TTL]:
                _dirs_cache.pop(stale, None)
    return dirs


def _matching_dirs(music_dir, artist_norm, max_depth=2):
    """Folders within *max_depth* of the music root whose name contains the
    artist (handles 'Artist - Year - Album' and 'Artist/Album' layouts)."""
    base = os.path.abspath(music_dir)
    out = []
    for root, dirs, _files in os.walk(base):
        depth = root[len(base):].count(os.sep)
        if depth >= max_depth:
            dirs[:] = []  # don't descend further; names only, no tag reads
        for d in dirs:
            if artist_norm and artist_norm in names.normalise(d):
                out.append(os.path.join(root, d))
    return out


# "03 - ", "1-03 ", "3. ": a number with no punctuation after it counts only
# when it has two digits, so "7 Years" keeps its 7.
_TRACK_NUMBER = re.compile(
    r"^\s*(?:\d{1,2}[-.](?=\d))?(?:\d{1,3}(?=\s*[-._)\]])|\d{2}(?=\s))[\s\-._)\]]*")
_FEAT = re.compile(r"[(\[]\s*(?:feat|ft|featuring)\b[^)\]]*[)\]]", re.IGNORECASE)


def _title_candidates(artist, stem):
    """What a file name may call its track: with and without the leading track
    number and the artist name ("03 - Artist - Title", "Artist - Album - 03 -
    Title", "03-artist-title")."""
    stem = _FEAT.sub("", stem).strip()
    bare = _TRACK_NUMBER.sub("", stem)
    out = [stem, bare]
    spaced = r"\s+[-\u2013\u2014]\s+|_-_"
    parts = re.split(spaced if re.search(spaced, bare) else "-", bare)
    # Whatever follows a segment that is only a number is the title.
    numbers = [i for i, part in enumerate(parts[:-1]) if part.strip().isdigit()]
    if numbers:
        parts = parts[numbers[-1] + 1:]
        out.append(" - ".join(parts))
    if len(parts) > 1 and names.same_name(artist, parts[0]):
        rest = " - ".join(parts[1:])
        out += [rest, _TRACK_NUMBER.sub("", rest)]
    return [c for c in out if c]


def find_track_file(artist, title):
    """Path to the user's own file for one track, or None.

    Looks only inside the folders already associated with that artist (plus any
    folder in the music root whose name matches them). The file name, less its
    track number and the artist, has to be the title (names.same_name): a title
    merely contained in it is another track. An exact one wins over one that
    carries an edition word.
    """
    title = _FEAT.sub("", title or "").strip()
    title_key = names.normalise(title)
    artist_norm = names.normalise(artist)
    if not title_key or not artist_norm:
        return None

    conn = db.get_connection()
    try:
        artist_id = db.find_artist_id(conn, artist)
    finally:
        conn.close()

    dirs = set()
    if artist_id is not None:
        dirs.update(f for f in db.get_artist_folders(artist_id) if os.path.isdir(f))
    music_dir = db.get_setting("music_directory") or ""
    if music_dir and os.path.isdir(music_dir):
        dirs.update(_artist_dirs(music_dir, artist_norm))

    loose = None
    for directory in _top_dirs(dirs):
        for root, _sub, files in os.walk(directory):
            for fname in sorted(files):
                base, ext = os.path.splitext(fname)
                if ext.lower() not in AUDIO_EXTENSIONS:
                    continue
                found = _title_candidates(artist, base)
                if any(names.normalise(c) == title_key for c in found):
                    return os.path.join(root, fname)
                if loose is None and any(names.same_name(title, c) for c in found):
                    loose = os.path.join(root, fname)
    return loose


def scan_artist(artist_id):
    """Rescan just one artist: walk their remembered folders plus any folders in
    the music root whose name matches the artist. Updates track_count, owned
    albums and the folder list. Returns a summary dict.
    """
    conn = db.get_connection()
    try:
        row = conn.execute(
            "SELECT id, name, sort_name FROM artists WHERE id = ?", (artist_id,)
        ).fetchone()
        spellings = db.artist_sort_names(conn, artist_id)
    finally:
        conn.close()
    if row is None:
        return {"error": "artist not found"}

    prefer_album = (db.get_setting("prefer_album_artist") or "true") != "false"

    dirs = {f for f in db.get_artist_folders(artist_id) if os.path.isdir(f)}
    music_dir = db.get_setting("music_directory") or ""
    if music_dir and os.path.isdir(music_dir):
        for spelling in spellings:
            dirs.update(_matching_dirs(music_dir, names.normalise(spelling)))

    count = 0
    albums = {}
    folders = set()
    read = []  # for scanned_files, so a quick scan doesn't read them again
    for d in _top_dirs(dirs):
        for root, _sub, files in os.walk(d):
            for fname in files:
                if os.path.splitext(fname)[1].lower() not in AUDIO_EXTENSIONS:
                    continue
                path = os.path.join(root, fname)
                name, _mbid, album, rg_mbid, quality = _extract(path, prefer_album)
                # Only count files that actually belong to this artist.
                if not name or name.lower() not in spellings or db.is_non_artist(name):
                    continue
                count += 1
                folders.add(root)
                try:
                    stat = os.stat(path)
                    read.append((path, stat.st_mtime, stat.st_size,
                                 db.owned_album_key(album) or None))
                except OSError:
                    pass
                if album:
                    ak = db.owned_album_key(album)
                    if ak:
                        alb = albums.setdefault(
                            ak, {"title": album.strip(), "rg_mbid": None, "format": None,
                                 "tracks": 0})
                        if rg_mbid and not alb["rg_mbid"]:
                            alb["rg_mbid"] = rg_mbid
                        alb["format"] = gaps.better_quality(alb["format"], quality)
                        alb["tracks"] += 1

    # Remote library sources (Plex/Subsonic/...): look this artist up on each
    # configured source. Network calls happen here, outside the DB write lock.
    from . import plugins  # local import avoids an import cycle at module load
    remote = []  # (source_key, label, {"albums": [...], "track_count": int})
    for plug in plugins.get_plugins("library"):
        if plug.key == "filesystem":
            continue
        try:
            if not plug.configured():
                continue
            # Sources match the name exactly, so ask for each spelling.
            answers = [plug.albums_for_artist(n)
                       for n in [row["name"], *spellings[1:]]]
        except Exception:  # noqa: BLE001 - a flaky source must not fail the scan
            caught("a flaky source must not fail the scan")
            continue
        if all(a is not None for a in answers):
            found = {}
            for answer in answers:
                db.add_albums(found, answer["albums"])
            remote.append((plug.key, plug.label, {
                "albums": list(found.values()),
                "track_count": sum(a.get("track_count") or 0 for a in answers)}))

    with db._write_lock:
        conn = db.get_connection()
        try:
            db.set_library_stat(conn, artist_id, "filesystem", count, increment=False)
            for alb in albums.values():
                db.mark_owned(conn, artist_id, alb["title"], alb["rg_mbid"],
                              source="filesystem", fmt=alb.get("format"),
                              tracks=alb.get("tracks"))
            db.record_artist_folders(conn, artist_id, folders)
            _stamp(conn, artist_id, albums)
            # An empty table means no full scan has filled it yet; a few rows
            # here would stop the next quick scan from running one.
            if conn.execute("SELECT 1 FROM scanned_files LIMIT 1").fetchone():
                for path, mtime, size, album_key in read:
                    _record_file(conn, path, mtime, size, artist_id, album_key)
            # Replace just this artist's rows for each remote source, leaving
            # other artists' owned data on that source untouched.
            for src_key, _label, res in remote:
                conn.execute(
                    "DELETE FROM owned_albums WHERE artist_id = ? AND source = ?",
                    (artist_id, src_key),
                )
                for alb in res["albums"]:
                    db.mark_owned(conn, artist_id, alb["title"], alb.get("rg_mbid"),
                                  source=src_key, fmt=alb.get("format"),
                                  tracks=alb.get("tracks"))
                if res.get("track_count"):
                    db.set_library_stat(conn, artist_id, src_key, res["track_count"], increment=False)
            db.recompute_track_count(conn, artist_id)
            conn.commit()
        finally:
            conn.close()

    return {
        "artist_id": artist_id,
        "files": count,
        "albums": len(albums),
        "folders": len(folders),
        "sources": [
            {"key": k, "label": lbl, "albums": len(res["albums"])}
            for k, lbl, res in remote
        ],
    }
