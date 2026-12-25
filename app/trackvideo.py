"""The video a track can be played from, for songs no catalogue will sample.

Last.fm's own player is a YouTube embed: every track page carries the video id
it plays in ``data-youtube-id``. For a remix or a one-off single -- the records
iTunes and Deezer have never heard of -- that id is the only way to hear the
thing, so it's read off the page here and played in an embed of our own rather
than sending anyone to Last.fm.

The page sits behind bot protection, so it's fetched with a browser TLS
fingerprint (curl_cffi) and, failing that, through the configured challenge
solver (app/plugins/solver). Ids and misses are both stored.
"""

import re
from urllib.parse import quote, urlsplit

import requests

from . import db, netguard, ratelimit
from .plugins import solver
from .log import caught

try:  # optional: the same impersonating client the AOTY scraper uses
    from curl_cffi import requests as cffi_requests
except ImportError:  # pragma: no cover - fall back to plain requests
    cffi_requests = None

LASTFM_BASE = "https://www.last.fm"

# How long a found id and a remembered miss stay usable comes from settings
# (store_keep_days / store_miss_days): a found id keeps working, while a miss
# is worth retrying -- the track page may not have had a video attached yet.

_IMPERSONATE = ("chrome", "chrome120", "chrome110")

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

# \w takes any alphabet here, so a lookalike id is read whole and then refused
# by _VIDEO_ID rather than cut short into a different one.
_ID_PATTERNS = (
    re.compile(r'data-youtube-id="([\w-]+)"'),
    re.compile(r'youtube\.com/watch\?v=([\w-]+)'),
    re.compile(r'youtu\.be/([\w-]+)'),
)
_VIDEO_ID = re.compile(r"[\w-]{8,15}", re.ASCII)
_PAGE_HOSTS = ("www.last.fm", "last.fm")


def _key(artist, title):
    return f"ytid:{(artist or '').strip().lower()}|{(title or '').strip().lower()}"


def track_page(artist, title):
    """Last.fm's canonical page for one track."""
    return (
        f"{LASTFM_BASE}/music/{quote((artist or '').strip(), safe='')}"
        f"/_/{quote((title or '').strip(), safe='')}"
    )


def _lastfm_page(url):
    """Is *url* a Last.fm music page? It comes from the client, so nothing
    else is ever requested for it."""
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return False
    # The whole netloc, so user info and ports don't get through.
    return (parts.scheme == "https" and parts.netloc.lower() in _PAGE_HOSTS
            and parts.path.startswith("/music/"))


def _fetch(url):
    """The page's HTML, or None. Browser fingerprint first, solver second.

    Every attempt is one request against Last.fm's website budget (see
    app/ratelimit.py). Raises ratelimit.Throttled when Last.fm is rate
    limiting us: that isn't a page without a video.
    """
    headers = {"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    if cffi_requests is not None:
        for target in _IMPERSONATE:
            try:
                resp = netguard.get(
                    url, headers=headers, impersonate=target, timeout=20,
                    send=lambda u, **kw: ratelimit.get(
                        u, max_wait=30, send=cffi_requests.request, **kw))
            except netguard.Blocked:
                return None  # redirected somewhere private: not for the solver
            except (ValueError, TypeError):
                continue  # this curl_cffi build doesn't know that profile
            except ratelimit.Throttled:
                raise
            except Exception:  # noqa: BLE001 - transport failure, try the solver
                caught("transport failure, try the solver", expected=True)
                break
            if resp.status_code == 200 and len(resp.text) > 20_000:
                return resp.text
            break
    try:
        resp = netguard.get(
            url, headers=headers, timeout=20,
            send=lambda u, **kw: ratelimit.get(u, max_wait=30, **kw))
        if resp.status_code == 200 and len(resp.text) > 20_000:
            return resp.text
    except ratelimit.Throttled:
        raise
    except netguard.Blocked:
        return None
    except requests.RequestException:
        pass
    # Still challenged: hand it to FlareSolverr, if the user set one up.
    try:
        solved = solver.fetch_html(url)
    except ratelimit.Throttled:
        raise
    except Exception:  # noqa: BLE001 - a solver failure is just a miss
        caught("a solver failure is just a miss", expected=True)
        solved = None
    return (solved or {}).get("html")


def _first_id(html):
    for pattern in _ID_PATTERNS:
        for found in pattern.finditer(html or ""):
            if _VIDEO_ID.fullmatch(found.group(1)):
                return found.group(1)
    return None


def for_track(artist, title, page_url=None, cached_only=False):
    """The YouTube id Last.fm plays for this track, or None.

    *page_url* is the track's own Last.fm page when a tracklist gave us one
    (anything that isn't a Last.fm music page is ignored); otherwise the canonical artist/title URL is used. *cached_only* answers
    from what's stored, or not at all.
    """
    if not artist or not title:
        return None
    cache_key = _key(artist, title)
    cached = db.get_json_cache(cache_key, max_age=db.cache_max_age("hit"))
    if cached and cached.get("id"):
        return cached["id"]
    # Stored {"id": null} is a remembered miss: honour it inside the miss TTL.
    if cached is not None and db.get_json_cache(
            cache_key, max_age=db.cache_max_age("miss")) is not None:
        return None

    if cached_only:
        return None
    video_id = None
    if not _lastfm_page(page_url):
        page_url = None
    try:
        for url in [u for u in (page_url, track_page(artist, title)) if u]:
            video_id = _first_id(_fetch(url))
            if video_id:
                break
    except ratelimit.Throttled:
        return None  # Last.fm is rate limiting us: ask again another time
    db.set_json_cache(cache_key, {"id": video_id})
    return video_id
