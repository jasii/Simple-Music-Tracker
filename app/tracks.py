"""Track lookups shared by the routes and the pre-load: stream URLs, top tracks, hot marks."""

from urllib.parse import urlencode

from flask import (
    request,
)

from . import (
    db,
    librarytrack,
    metadata,
    prewarm,
    preview,
    savedaudio,
)


# How many of an album's tracks may be called hot, and how close to the
# album's best a track has to be to earn it. Without both, an album of evenly
# played tracks would light up end to end and say nothing.
_HOT_TRACK_LIMIT = 3
_HOT_TRACK_SHARE = 0.5


def _mark_hot_tracks(artist, tracks, cached_only=False):
    """Flag the tracks listeners actually play.

    Matched against the artist's top tracks, which are already cached for a
    fortnight, so an album page costs no extra API call after the first.
    """
    top = metadata.top_tracks(artist, limit=50, cached_only=cached_only)
    real = {}   # match key -> real play count (ListenBrainz, Last.fm)
    score = {}  # match key -> ranking score, comparable within one source
    for pos, t in enumerate(top):
        key = db.match_key(t["name"])
        if t.get("playcount"):
            real[key] = t["playcount"]
            score[key] = t["playcount"]
        else:
            # No play count (Deezer gives only a popularity rank, and its list
            # is already in popularity order): rank by list position instead.
            score[key] = len(top) - pos
    for track in tracks:
        key = db.match_key(track.get("name"))
        track["playcount"] = real.get(key)
        track["popularity"] = score.get(key)
        track["hot"] = False
    ranked = sorted(
        (t for t in tracks if t.get("popularity")),
        key=lambda t: t["popularity"],
        reverse=True,
    )
    if not ranked:
        return tracks
    best = ranked[0]["popularity"]
    for track in ranked[:_HOT_TRACK_LIMIT]:
        if track["popularity"] >= best * _HOT_TRACK_SHARE:
            track["hot"] = True
    return tracks


def _track_stream_url(artist, title):
    """The in-app URL that plays one track (library copy, else a sample)."""
    return "/api/track-stream?" + urlencode({"artist": artist, "title": title})


def audio_lookups_paused():
    """Should a page's request for audio stay off the network right now?

    Yes while the pre-load runs (app/prewarm.py): it's working through the
    same releases and spending the catalogues' request budgets, so a page
    plays what's already been found -- your library, saved files, stored
    previews -- and says "paused" for the rest instead of adding to the load.
    """
    return prewarm.running()


def _top_tracks_limit():
    try:
        return max(1, min(int(request.args.get("limit") or 5), 10))
    except (TypeError, ValueError):
        return 5


def top_tracks_playable(artist, limit, cached_only=False):
    """An artist's top tracks, each with where it plays from.

    Names and playcounts come from the top-tracks sources (ListenBrainz,
    Last.fm); the sample URLs from the keyless catalogues (see app/preview.py). All of it is stored, so this is one round
    of lookups per artist -- which the pre-load job pays ahead of time.
    *cached_only* answers from what's stored, asking no outside service.
    """
    tracks = metadata.top_tracks(artist, limit=limit, cached_only=cached_only)
    # The user's own copy beats a thirty-second sample, so ask the libraries
    # first and only look a sample up for what they haven't got.
    owned = librarytrack.markers(artist, [t["name"] for t in tracks])
    # A sample already on disk needs no catalogue asked about it.
    saved = {t["name"]: savedaudio.find(artist, t["name"])
             for t in tracks if not owned.get(t["name"])}
    samples = preview.for_tracks(
        artist, [t["name"] for t in tracks
                 if not owned.get(t["name"]) and not saved.get(t["name"])],
        cached_only=cached_only,
    )
    for track in tracks:
        mark = owned.get(track["name"]) or {}
        on_disk = saved.get(track["name"])
        track["preview"] = samples.get(track["name"])
        track["library"] = mark.get("label")
        # Where that copy lives, so the player can credit it with a link.
        track["library_url"] = mark.get("url")
        track["library_icon"] = mark.get("icon")
        if on_disk:
            track["preview"] = _track_stream_url(artist, track["name"])
            track["library"] = on_disk.get("label")
            track["library_url"] = on_disk.get("page_url")
            track["library_icon"] = on_disk.get("icon")
        elif not mark and track["preview"]:
            # Not ours: say which catalogue the sample came from instead.
            sample = preview.cached_details(artist, track["name"]) or {}
            track["library"] = sample.get("label")
            track["library_url"] = sample.get("page")
            track["library_icon"] = sample.get("icon")
        track["album"] = mark.get("album")
        track["full"] = bool(mark)
        track["duration"] = mark.get("duration")
        track["stream"] = (
            _track_stream_url(artist, track["name"])
            if mark or track["preview"]
            else None
        )
    return tracks
