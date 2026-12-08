"""Metadata from ListenBrainz: what an artist's listeners actually play.

Keyless and open, so it answers an artist's top tracks and tags for everyone,
Last.fm key or not. It is keyed by MusicBrainz artist id: the id stored on the
library row wins, else one is looked up by name through MusicBrainz.
"""

from ... import db, listenbrainz, musicbrainz, wikipedia
from . import MetadataPlugin, register


_FETCHED = 50


def stored_mbid(name, artist_id=None):
    """The MusicBrainz id stored on a library artist row, or None."""
    conn = db.get_connection()
    try:
        if artist_id:
            row = conn.execute("SELECT mbid FROM artists WHERE id = ?",
                               (artist_id,)).fetchone()
        else:
            row = conn.execute(
                "SELECT mbid FROM artists WHERE name = ? COLLATE NOCASE "
                "AND mbid IS NOT NULL AND mbid != '' LIMIT 1", (name,)).fetchone()
    finally:
        conn.close()
    return row["mbid"] if row and row["mbid"] else None


def artist_mbid(name, artist_id=None, cached_only=False):
    """An artist's MusicBrainz id: the stored one first, else a name search.

    With *cached_only* a name search is only read from storage, never made.
    """
    stored = stored_mbid(name, artist_id)
    if stored:
        return stored
    if not name:
        return None
    if cached_only:
        entry = db.get_json_cache(
            f"mbsearch:{name.strip().lower()}",
            max_age=db.resolve_max_age(db.FROM_SETTINGS, "hit"))
        return entry.get("value") if entry else None
    try:
        return musicbrainz.resolve_mbid(name)
    except Exception:  # noqa: BLE001 - MusicBrainz down is "no answer", not an error
        return None


class ListenBrainzMetadata(MetadataPlugin):
    key = "listenbrainz"
    icon = "listenbrainz"
    label = "ListenBrainz"
    description = (
        "An artist's most played tracks and their tags, and an album's tags and "
        "cover, from ListenBrainz and MusicBrainz's open data. No account or "
        "key needed."
    )
    provides = ("artist_genres", "artist_bio", "artist_similar", "top_tracks",
                "top_tags", "album_art", "album_tags")

    def artist_info(self, name, artist_id=None, cached_only=False):
        """{genres, bio, listeners}: whichever of them ListenBrainz and
        Wikipedia could answer. The photo is the Deezer plugin's."""
        mbid = artist_mbid(name, artist_id, cached_only)
        if not mbid:
            return None
        tags = listenbrainz.artist_tags(mbid, limit=10, cached_only=cached_only)
        bio = wikipedia.artist_bio(mbid, cached_only=cached_only)
        listeners = (listenbrainz.artist_listeners(mbid, cached_only=cached_only)
                     or {}).get("listeners")
        info = {}
        if tags:
            info["genres"] = [t["name"] for t in tags]
        if bio:
            info["bio"] = bio
        if listeners:
            info["listeners"] = listeners
        return info or None

    def similar_artists(self, name):
        found = listenbrainz.similar_artists(artist_mbid(name))
        return [{"name": a["name"], "score": a["score"], "url": None,
                 "mbid": a.get("mbid")} for a in found or []]

    def _release_group(self, artist, title, mbid, cached_only):
        """The release group to ask about: the stored id first, else a name match."""
        if mbid:
            return mbid
        if cached_only:
            return musicbrainz.cached_release_group(artist, title)
        return musicbrainz.find_release_group(artist, title)

    def album_info(self, artist, title, mbid=None, cached_only=False):
        rg = self._release_group(artist, title, mbid, cached_only)
        info = listenbrainz.release_group_info(rg, cached_only=cached_only)
        if not info:
            return None
        # ListenBrainz only names a cover when the archive holds one, so unlike
        # the derived URL this one isn't a guess.
        image = musicbrainz.cover_art_url(rg) if info.get("caa_id") else None
        tags = [t["name"] for t in info.get("tags") or []]
        if not image and not tags:
            return None
        return {"image_url": image, "tags": tags}

    def album_art(self, artist, title, mbid=None):
        return (self.album_info(artist, title, mbid) or {}).get("image_url")

    def top_tracks(self, name, mbid=None, limit=5, cached_only=False):
        mbid = mbid or artist_mbid(name, cached_only=cached_only)
        # Always asked for in one size and sliced here: the response is over a
        # megabyte, and a page wanting five shouldn't cost a second fetch when
        # the album page wants fifty.
        found = listenbrainz.top_tracks(mbid, limit=_FETCHED, cached_only=cached_only)
        if not found:
            return None
        return [{"name": t["name"], "url": None, "playcount": t["plays"],
                 "mbid": t.get("mbid"), "album": t.get("album")}
                for t in found[:limit]]

    def top_tags(self, name, mbid=None, limit=5, cached_only=False):
        mbid = mbid or artist_mbid(name, cached_only=cached_only)
        found = listenbrainz.artist_tags(mbid, limit=limit, cached_only=cached_only)
        return [t["name"] for t in found or []] or None


register(ListenBrainzMetadata())
