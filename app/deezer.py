"""Deezer lookups: artist photos and album covers, no API key needed.

Deezer is the one free catalogue with a press photo for nearly every artist,
including the small ones Last.fm has nothing for, and its covers are served at
1000x1000. Its search matches loosely, though -- a search for one band finds
tribute acts and soundalikes -- so every result has to agree on the name (see
app/names.py) before it's offered.

Answers and misses are both cached; the pacing lives in app/preview.py, which
talks to the same host for track samples, so the whole app keeps one queue.
"""

from . import db, names
from .preview import _paced_get

SEARCH_ARTIST = "https://api.deezer.com/search/artist"
SEARCH_ALBUM = "https://api.deezer.com/search/album"
ALBUM_TRACKS = "https://api.deezer.com/album/{}/tracks"
ARTIST_TOP = "https://api.deezer.com/artist/{}/top"

# How many photos to keep for the artwork picker.
_MAX_IMAGES = 4

# Deezer answers for an artist it has no picture of with the same URL minus the
# id -- ".../images/artist//1000x1000-...jpg" -- which serves a grey square.
_NO_PICTURE = "/artist//"


# Versioned: a remembered miss is only as good as the name matching that
# produced it, and the rules in app/names.py have since learned that a leading
# "The" and a spelled-out "and" are spelling, not identity.
def _artist_key(name):
    return f"dzartist2:{(name or '').strip().lower()}"


def _tracks_key(artist, title):
    return f"dztracks1:{(artist or '').strip().lower()}|{(title or '').strip().lower()}"


def _album_key(artist, title):
    return f"dzalbum2:{(artist or '').strip().lower()}|{(title or '').strip().lower()}"


def _cached(key):
    """(hit, value): a stored answer, honouring the shorter TTL for a miss."""
    stored = db.get_json_cache(key, max_age=db.cache_max_age("hit"))
    # A stored miss ({"cover": null}, {"images": []}) is still a non-empty
    # dict: it only counts under the miss TTL below, or it would never expire.
    if stored and any(stored.values()):
        return True, stored
    if stored is not None and db.get_json_cache(
            key, max_age=db.cache_max_age("miss")) is not None:
        return True, stored
    return False, None


def artist_images(name, cached_only=False):
    """Every photo Deezer has for this artist, biggest size first.

    *cached_only* answers from the cache or not at all, for callers that walk
    the whole library and can't afford a lookup per artist.
    """
    if not name:
        return []
    key = _artist_key(name)
    hit, stored = _cached(key)
    if hit:
        return (stored or {}).get("images") or []
    if cached_only:
        return []

    data = _paced_get(SEARCH_ARTIST, {"q": name, "limit": 10})
    if data is None:
        return []  # Deezer didn't answer: not a miss worth remembering
    images = []
    for row in data.get("data") or []:
        if not names.same_name(name, row.get("name")):
            continue
        url = row.get("picture_xl") or row.get("picture_big") or row.get("picture")
        if url and _NO_PICTURE in url:
            continue
        if url and url not in images:
            images.append(url)
        if len(images) >= _MAX_IMAGES:
            break
    db.set_json_cache(key, {"images": images})
    return images


def album_cover(artist, title):
    """Deezer's cover for one release, or None."""
    if not artist or not title:
        return None
    key = _album_key(artist, title)
    hit, stored = _cached(key)
    if hit:
        return (stored or {}).get("cover")

    # The field query is exact and misses records Deezer does have under a
    # slightly different spelling, so a plain search is tried after it. Both
    # still have to agree on artist *and* title -- a loose search for one album
    # happily returns a different artist's record with a similar name.
    cover = None
    failed = False
    for query in (f'artist:"{artist}" album:"{title}"', f"{artist} {title}"):
        data = _paced_get(SEARCH_ALBUM, {"q": query, "limit": 5})
        if data is None:
            failed = True
            continue
        for row in data.get("data") or []:
            if not names.same_name(artist, (row.get("artist") or {}).get("name")):
                continue
            if not names.same_name(title, row.get("title")):
                continue
            cover = row.get("cover_xl") or row.get("cover_big") or row.get("cover")
            if cover:
                break
        if cover:
            break
    if cover or not failed:
        db.set_json_cache(key, {"cover": cover})
    return cover


def album_tracks(artist, title):
    """One release's tracklist from Deezer: [{name, duration, url}].

    [] when Deezer hasn't got it, None when Deezer didn't answer. Found by
    the same artist-and-title agreement as a cover; the search runs twice
    for the same reason (the field query is too exact on its own).
    """
    if not artist or not title:
        return []
    key = _tracks_key(artist, title)
    hit, stored = _cached(key)
    if hit:
        return (stored or {}).get("tracks") or []

    album_id = None
    failed = False
    for query in (f'artist:"{artist}" album:"{title}"', f"{artist} {title}"):
        data = _paced_get(SEARCH_ALBUM, {"q": query, "limit": 10})
        if data is None:
            failed = True
            continue
        for row in data.get("data") or []:
            if (names.same_name(artist, (row.get("artist") or {}).get("name"))
                    and names.same_name(title, row.get("title"))):
                album_id = row.get("id")
                break
        if album_id:
            break
    if not album_id:
        if failed:
            return None
        db.set_json_cache(key, {"tracks": []})
        return []

    data = _paced_get(ALBUM_TRACKS.format(int(album_id)), {"limit": 100})
    if data is None:
        return None
    tracks = [{"name": row["title"], "duration": row.get("duration") or None,
               "url": row.get("link")}
              for row in data.get("data") or [] if row.get("title")]
    db.set_json_cache(key, {"tracks": tracks})
    return tracks


def _top_key(name, limit):
    return f"dztop1:{(name or '').strip().lower()}|{limit}"


def top_tracks(name, limit=10, cached_only=False):
    """An artist's most popular tracks on Deezer: [{name, rank, preview, url,
    album}], best first. Deezer publishes a rank, not a play count.

    [] when there's none (or, with *cached_only*, nothing stored); None when
    Deezer didn't answer. Only real answers are stored.
    """
    if not name:
        return None
    key = _top_key(name, limit)
    hit, stored = _cached(key)
    if hit:
        return (stored or {}).get("tracks") or []
    if cached_only:
        return []

    data = _paced_get(SEARCH_ARTIST, {"q": name, "limit": 10})
    if data is None:
        return None
    artist_id = None
    for row in data.get("data") or []:
        if row.get("id") and names.same_name(name, row.get("name")):
            artist_id = row["id"]
            break
    if artist_id is None:
        db.set_json_cache(key, {"tracks": []})
        return []
    top = _paced_get(ARTIST_TOP.format(int(artist_id)), {"limit": limit})
    if top is None:
        return None
    tracks = [{"name": row["title"], "rank": row.get("rank") or 0,
               "preview": row.get("preview") or None, "url": row.get("link"),
               "album": (row.get("album") or {}).get("title")}
              for row in top.get("data") or [] if row.get("title")]
    db.set_json_cache(key, {"tracks": tracks})
    return tracks
