"""Metadata from Deezer: artist photos, album covers and top tracks.

The most reliable source of a photo for a small artist, and it needs no key or
account. It has no biography and no usable genre tags, so it only claims what
it can actually answer.
"""

from ... import deezer, preview
from . import MetadataPlugin, register


class DeezerMetadata(MetadataPlugin):
    key = "deezer"
    icon = "deezer"
    label = "Deezer"
    description = (
        "Artist photos (1000x1000) and album covers from Deezer's public "
        "catalogue. No API key or account needed."
    )
    enabled_setting = "metadata_deezer_enabled"
    provides = ("artist_image", "album_art", "track_preview",
               "top_tracks")

    def artist_images(self, name, artist_id=None, cached_only=False):
        return deezer.artist_images(name, cached_only=cached_only)

    def artist_info(self, name, artist_id=None, cached_only=False):
        images = deezer.artist_images(name, cached_only=cached_only)
        return {"image_url": images[0] if images else None}

    def top_tracks(self, name, mbid=None, limit=5, cached_only=False):
        found = deezer.top_tracks(name, limit=limit, cached_only=cached_only)
        if not found:
            return None
        # Deezer has a popularity rank, not a play count: carry it as `rank`
        # and leave playcount empty so it is never shown as plays.
        return [{"name": t["name"], "url": t.get("url"), "playcount": None,
                 "rank": t.get("rank"),
                 "preview": t.get("preview"), "album": t.get("album")}
                for t in found[:limit]]

    def album_art(self, artist, title, mbid=None):
        return deezer.album_cover(artist, title)

    def track_preview(self, artist, title, page_url=None, cached_only=False):
        url = preview.from_source("deezer", artist, title, cached_only=cached_only)
        if not url:
            return None
        return {"kind": "sample", "label": "Deezer", "stream_url": url,
                "source_url": preview.page_from_source("deezer", artist, title)}


register(DeezerMetadata())
