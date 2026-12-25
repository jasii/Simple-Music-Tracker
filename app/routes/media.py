"""Images and audio: the artwork proxy, track sources and streams, search links."""

import re
from urllib.parse import urlencode

from flask import (
    abort,
    Blueprint,
    jsonify,
    redirect,
    request,
    send_file,
)

from .. import (
    album as album_detail,
    artwork,
    db,
    librarytrack,
    playable,
    preview,
    savedaudio,
    videoaudio,
)
from ..plugins import search as search_plugins  # registers search-link plugins
from ..log import caught
from ..tracks import _mark_hot_tracks, audio_lookups_paused

bp = Blueprint("media", __name__)


# --- pages ------------------------------------------------------------------

# Pages are served by the React single-page app (see serve_spa below); the nav
# config those tabs need is exposed at /api/nav, and the routes that used to
# render Jinja templates have moved to the client (React Router).


@bp.after_request
def _art_headers(resp):
    """Whatever /art answers with, a browser must treat it as inert."""
    if request.path == "/art":
        resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Content-Disposition"] = "inline"
    return resp


@bp.route("/art")
def art_proxy():
    """Serve cached album art from disk, fetching + saving it on first request.

    Only public http(s) images are fetched (netguard): anything pointing at a
    private address 404s without a request being made. The browser is never
    redirected to the URL it passed in, so /art can't be used to bounce
    someone elsewhere.
    """
    url = request.args.get("u")
    if not url or not url.lower().startswith(("http://", "https://")):
        abort(404)
    path = artwork.cached_path(url)
    if not path:
        if (db.get_setting("cache_images") or "true") == "false":
            # Caching off: pass the image through without keeping it.
            got = artwork.fetch_bytes(url)
            if not got:
                abort(404)
            data, ctype = got
            return data, 200, {"Content-Type": ctype, "Cache-Control": "private, max-age=86400"}
        path = artwork.fetch(url)
        # A confirmed miss (CAA has no front image for this release-group)
        # is cached by the browser too, so it isn't asked for again soon.
        if not path and artwork.negative_cached(url):
            return "", 404, {"Cache-Control": "private, max-age=86400"}
    ctype = artwork.content_type(path) if path else None
    if ctype:
        artwork.touch(path)
        resp = send_file(path, mimetype=ctype)
        # Files are keyed by the URL's hash, so the bytes for a given /art?u=
        # never change -- safe to cache forever.
        resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
        return resp
    abort(404)


@bp.route("/api/album-art")
def api_album_art():
    """Resolve a working cover-art URL for a release (Last.fm, CAA fallback).

    Used by the discography to recover real art when its seeded CAA URL 404s.
    Params: artist, title, mbid?.
    """
    artist = (request.args.get("artist") or "").strip()
    title = (request.args.get("title") or "").strip()
    if not artist or not title:
        return jsonify({"error": "artist and title are required"}), 400
    mbid = (request.args.get("mbid") or "").strip() or None
    return jsonify(album_detail.resolve_album_art(artist, title, mbid))


@bp.route("/api/track-source")
def api_track_source():
    """What to play one track from, without starting to play it.

    Answers with the in-app stream URL when the audio can come from here (a
    library copy, or a thirty-second sample), else the YouTube id Last.fm's own
    player uses -- so a remix no catalogue carries still plays on this page
    rather than sending someone to last.fm. Params: artist, title, url?.
    """
    artist = (request.args.get("artist") or "").strip()
    title = (request.args.get("title") or "").strip()
    if not artist or not title:
        return jsonify({"error": "artist and title are required"}), 400

    paused = audio_lookups_paused()
    found = playable.resolve_one(
        artist, title, (request.args.get("url") or "").strip() or None,
        cached_only=paused,
    )
    if paused and found.get("kind") == "none":
        found["paused"] = True
    return jsonify(found)


_HYPEM_ID = re.compile(r"^[0-9a-z]{1,16}$")


@bp.route("/api/hypem-stream/<item_id>")
def api_hypem_stream(item_id):
    """A song a blog posted, as Hype Machine streams it: the whole track.

    Hype Machine answers with a redirect to wherever the blog's file lives
    (Bandcamp, a file host), signed fresh each time -- so this redirects to
    it on every play rather than storing where it pointed, and saves the song
    behind the play (see app/savedaudio.py). Params: artist, title, album --
    what to name the saved file.
    """
    if not _HYPEM_ID.match(item_id or ""):
        return jsonify({"error": "bad item id"}), 400
    saved = savedaudio.find_hypem(item_id)
    if saved:
        return savedaudio.respond(saved)
    artist = (request.args.get("artist") or "").strip()
    title = (request.args.get("title") or "").strip()
    # Saved behind the play -- unless the pre-load is running, which saves
    # these itself and is already using Hype Machine's request budget.
    if artist and title and not audio_lookups_paused():
        savedaudio.save_async(savedaudio.save_hypem, item_id, artist, title,
                              (request.args.get("album") or "").strip() or None)
    return redirect(f"https://hypem.com/serve/public/{item_id}")


@bp.route("/api/album/playable")
def api_album_playable():
    """Which of a release's tracks can be played, and from where.

    Params: artist, title. The first call for a release starts a background
    pass (a library search, a catalogue lookup and, for what neither has, a
    read of Last.fm's track page) and answers running=True, publishing each
    answer as it lands so the page fills in row by row.
    """
    artist = (request.args.get("artist") or "").strip()
    title = (request.args.get("title") or "").strip()
    if not artist or not title:
        return jsonify({"error": "artist and title are required"}), 400
    paused = audio_lookups_paused()
    detail = album_detail.get_album_detail(
        artist, title, mbid=(request.args.get("mbid") or "").strip() or None,
        cached_only=paused,
    )
    tracks = [(t.get("name"), t.get("url")) for t in detail.get("tracks") or []]
    state = playable.status(artist, title, tracks, build=not paused)
    if paused and not state["ready"]:
        # Nothing new is looked up while the pre-load runs: what the caches
        # already know is filled in, and the page is told why that's all.
        for name, page_url in tracks:
            if name and name not in state["tracks"]:
                state["tracks"][name] = playable.resolve_one(
                    artist, name, page_url, cached_only=True)
        state["progress"] = {"done": len(state["tracks"]), "total": len(state["order"])}
        state["paused"] = True
    if request.args.get("hot") == "1":
        # The tracklist, most played on Last.fm first: what a sampler that
        # plays only a few tracks of each release should start with.
        marked = _mark_hot_tracks(artist, [{"name": t} for t, _u in tracks if t],
                                  cached_only=paused)
        state["ranked"] = [t["name"] for t in sorted(
            (t for t in marked if t.get("popularity")),
            key=lambda t: -t["popularity"])]
    return jsonify(state)


@bp.route("/api/track-stream")
def api_track_stream():
    """Play one track: the user's own copy if a library has it, else a sample.

    All audio is served from here, so a page never sees a Subsonic token, a
    Plex token or a path on disk, and a library that has since lost the track
    falls back to the thirty-second preview instead of failing.
    """
    artist = (request.args.get("artist") or "").strip()
    title = (request.args.get("title") or "").strip()
    if not artist or not title:
        return jsonify({"error": "artist and title are required"}), 400
    try:
        _plugin, found = librarytrack.locate(artist, title)
        if found:
            return librarytrack.respond(found, request.headers.get("Range"))
    except Exception:  # noqa: BLE001 - a sick library shouldn't kill playback
        caught("a sick library shouldn't kill playback")
        pass
    saved = savedaudio.find(artist, title)
    if saved:
        return savedaudio.respond(saved)
    # While the pre-load runs, only what's already been found plays.
    paused = audio_lookups_paused()
    sample = preview.for_track(artist, title, cached_only=paused)
    if sample:
        # Kept behind the play, so the next one comes off the disk (the
        # pre-load saves its own while it runs).
        if not paused:
            savedaudio.save_async(savedaudio.save, artist, title,
                                  (request.args.get("album") or "").strip() or None)
        return redirect(sample)
    # Nothing sells it: play the audio out of the video a source found, so it
    # goes through the same player as everything else (see app/videoaudio.py).
    found = playable.resolve_one(artist, title, cached_only=paused)
    if found.get("youtube_id") and (not paused or videoaudio.on_disk(found["youtube_id"])):
        # Its own proxy rather than the library one: the CDN only serves this
        # in pieces (see app/videoaudio.py).
        streamed = videoaudio.respond(found["youtube_id"],
                                      request.headers.get("Range"))
        if streamed is not None:
            return streamed
    return jsonify({"error": "no audio for that track", "paused": paused}), 404


def art_url(url):
    """The in-app address of a remote image, through the on-disk cache."""
    return "/art?" + urlencode({"u": url})


@bp.route("/api/search-links")
def api_search_links():
    """The user's own search sites, for the icons beside every release.

    Each: {name, url (a template with {query}/{artist}/{album}), icon (where
    to load the icon from)}. The icon is an in-app URL, so a site's favicon is
    looked up once, on the server, and served from the image cache after.
    """
    out = []
    for index, site in enumerate(search_plugins.all_sites()):
        out.append({
            "name": site["name"],
            "url": site["url"],
            "icon": (art_url(site["icon"]) if site["icon"] else
                     f"/api/search-links/{index}/icon?v={search_plugins.version(site)}"),
        })
    return jsonify({"links": out})


@bp.route("/api/search-links/<int:index>/icon")
def api_search_link_icon(index):
    """One search site's favicon, through the image cache. 404 when it has none."""
    sites = search_plugins.all_sites()
    if index >= len(sites):
        abort(404)
    icon = search_plugins.site_icon(sites[index])
    if not icon:
        return "", 404, {"Cache-Control": "public, max-age=3600"}
    resp = redirect(art_url(icon))
    # Keyed by ?v=, which changes with the site: a long cache is safe.
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp
