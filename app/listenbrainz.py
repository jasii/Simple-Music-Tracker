"""ListenBrainz client: popularity, tags, listeners, similar artists, user stats.

ListenBrainz asks for at most one request a second and a descriptive
User-Agent (shared with MusicBrainz). The pace is kept by app/ratelimit.py,
which covers both api.listenbrainz.org and labs.api.listenbrainz.org. Read
endpoints need no token.

Every function returns parsed data, or None when ListenBrainz couldn't answer
(network, rate limit, 5xx after retries, HTTP 204 "nothing yet", an unknown
id); user_top_artists tells a 204 apart with STATS_NOT_READY. None is never "nothing there" and is never stored; an answer that really
is empty (an artist it has no data for) is [] and may be cached.
"""

import time
from urllib.parse import quote

import requests

from . import db, musicbrainz, ratelimit

LB_BASE = "https://api.listenbrainz.org/1"
LABS_BASE = "https://labs.api.listenbrainz.org"

# The labs similar-artists endpoint is undocumented and wants an algorithm
# string; without one it answers 400. Kept in one place in case it changes.
SIMILAR_ALGORITHM = ("session_based_days_9000_session_300_"
                     "contribution_5_threshold_15_limit_50_skip_30")

# Transient server errors worth another try. 429 is app/ratelimit.py's: it
# waits out X-RateLimit-Reset-In and then raises Throttled if that's too long.
_RETRY_STATUSES = {500, 502, 503, 504}
_MAX_RETRIES = 3
_TIMEOUT = (10, 30)
# A page waits for a slot no longer than this; background callers can pass more.
_MAX_WAIT = 30
# Pause after an HTML challenge page; longer than _MAX_WAIT so a page asking
# during it gives up at once rather than sleeping.
_CHALLENGE_COOLDOWN = 60

# What _get returns for HTTP 204: the service understood but has nothing yet.
_NO_CONTENT = object()
# What user_top_artists returns for it: stats ListenBrainz hasn't calculated.
STATS_NOT_READY = "stats_not_ready"

# Our period names (Last.fm's) to ListenBrainz's stats ranges.
RANGES = {
    "7day": "week",
    "1month": "month",
    "3month": "quarter",
    "6month": "half_yearly",
    "12month": "year",
    "overall": "all_time",
}


def _backoff_seconds(attempt):
    return 0.3 * (2 ** attempt)


def _retry_delay(resp, attempt):
    """Seconds before the next try: Retry-After if sent, else backoff; capped at 10."""
    delay = _backoff_seconds(attempt)
    try:
        delay = max(delay, float(resp.headers.get("Retry-After")))
    except (TypeError, ValueError, AttributeError):
        pass
    return min(delay, 10)


def _get(url, params=None):
    """GET *url*; parsed JSON, _NO_CONTENT for a 204, None for no usable answer."""
    for attempt in range(_MAX_RETRIES + 1):
        try:
            resp = ratelimit.get(
                url, params=params, max_wait=_MAX_WAIT, timeout=_TIMEOUT,
                headers={"User-Agent": musicbrainz.user_agent(),
                         "Accept": "application/json"})
        except ratelimit.Throttled:
            return None
        except (requests.ConnectionError, requests.Timeout):
            if attempt >= _MAX_RETRIES:
                return None
            time.sleep(min(_backoff_seconds(attempt), 10))
            continue
        if resp.status_code in _RETRY_STATUSES:
            if attempt >= _MAX_RETRIES:
                return None
            time.sleep(_retry_delay(resp, attempt))
            continue
        if resp.status_code == 204:
            return _NO_CONTENT
        if resp.status_code >= 400:
            return None
        if "html" in str(resp.headers.get("Content-Type", "")).lower():
            # A bot challenge ("Verifying your browser") served as a 200. Not
            # an answer and not "nothing there": leave the host alone a while
            # so pages fail fast instead of hammering it.
            ratelimit.back_off(url, _CHALLENGE_COOLDOWN)
            return None
        try:
            return resp.json()
        except ValueError:
            return None
    return None


def _cached(key, fetch, ttl=db.FROM_SETTINGS, miss_ttl=db.FROM_SETTINGS):
    """Stored answer for *key*, else *fetch()*; a None result is not stored."""
    ttl = db.resolve_max_age(ttl, "hit")
    entry = db.get_json_cache(key, max_age=ttl)
    if entry is not None:
        value = entry.get("value")
        if value:
            return value
        # A remembered empty answer is only trusted inside the shorter window.
        fresh = db.get_json_cache(key, max_age=db.resolve_max_age(miss_ttl, "miss"))
        if fresh is not None:
            return fresh.get("value")
    value = fetch()
    if value is not None:
        db.set_json_cache(key, {"value": value})
    return value


def top_tracks_key(mbid, limit):
    return f"lbtop:{mbid}:{limit}"


def top_tracks(mbid, limit=10, cached_only=False):
    """An artist's most listened recordings: [{name, mbid, album, listeners,
    plays}], most popular first. [] when ListenBrainz has none; None when it
    couldn't answer (or, with *cached_only*, when nothing is stored).

    The full response is over a megabyte, so only the slice is cached.
    """
    if not mbid:
        return None
    key = top_tracks_key(mbid, limit)
    if cached_only:
        entry = db.get_json_cache(key, max_age=db.resolve_max_age(db.FROM_SETTINGS, "hit"))
        return entry.get("value") if entry else None

    def fetch():
        data = _get(f"{LB_BASE}/popularity/top-recordings-for-artist/{mbid}")
        if not isinstance(data, list):
            return None
        rows = sorted(data, key=lambda r: r.get("total_listen_count") or 0, reverse=True)
        return [{
            "name": r.get("recording_name"),
            "mbid": r.get("recording_mbid"),
            "album": r.get("release_name"),
            "release_mbid": r.get("release_mbid"),
            "plays": r.get("total_listen_count") or 0,
            "listeners": r.get("total_user_count") or 0,
        } for r in rows[:limit] if r.get("recording_name")]
    return _cached(top_tracks_key(mbid, limit), fetch)


def artist_tags(mbid, limit=10, cached_only=False):
    """An artist's tags by vote count: [{name, count}], or None.

    With *cached_only*, None unless the answer is already stored.
    """
    if not mbid:
        return None
    if cached_only:
        entry = db.get_json_cache(f"lbtags:{mbid}",
                                  max_age=db.resolve_max_age(db.FROM_SETTINGS, "hit"))
        found = entry.get("value") if entry else None
        return found[:limit] if found is not None else None

    def fetch():
        data = _get(f"{LB_BASE}/metadata/artist/",
                    {"artist_mbids": mbid, "inc": "tag"})
        if not isinstance(data, list):
            return None
        tags = []
        for artist in data:
            tags.extend(((artist.get("tag") or {}).get("artist")) or [])
        return _tag_list(tags)
    found = _cached(f"lbtags:{mbid}", fetch)
    return found[:limit] if found is not None else None


def release_group_info(rg_mbid, limit=10, cached_only=False):
    """{name, date, type, caa_id, caa_release_mbid, artist, tags} or None.

    {} when ListenBrainz doesn't know the release group. With *cached_only*
    only a stored answer is returned (None when there isn't one).
    """
    if not rg_mbid:
        return None

    def fetch():
        data = _get(f"{LB_BASE}/metadata/release_group/",
                    {"release_group_mbids": rg_mbid, "inc": "tag artist"})
        if not isinstance(data, dict):
            return None
        entry = data.get(rg_mbid)
        if not entry:
            return {}
        group = entry.get("release_group") or {}
        artist = entry.get("artist") or {}
        return {
            "name": group.get("name"),
            "date": group.get("date"),
            "type": group.get("type"),
            "caa_id": group.get("caa_id"),
            "caa_release_mbid": group.get("caa_release_mbid"),
            "artist": artist.get("name"),
            "tags": _tag_list((entry.get("tag") or {}).get("release_group")),
        }
    if cached_only:
        entry = db.get_json_cache(f"lbrg:{rg_mbid}",
                                  max_age=db.resolve_max_age(db.FROM_SETTINGS, "hit"))
        found = entry.get("value") if entry else None
    else:
        found = _cached(f"lbrg:{rg_mbid}", fetch)
    if found and "tags" in found:
        found = dict(found, tags=found["tags"][:limit])
    return found


def _tag_list(tags):
    """[{tag, count}] from ListenBrainz to [{name, count}], busiest first."""
    merged = {}
    for t in tags or []:
        name = (t.get("tag") or "").strip()
        if name:
            merged[name] = merged.get(name, 0) + (t.get("count") or 0)
    return [{"name": n, "count": c}
            for n, c in sorted(merged.items(), key=lambda kv: -kv[1])]


def artist_listeners(mbid, cached_only=False):
    """{listeners, plays}: distinct listeners and total plays, or None.

    With *cached_only*, None unless the answer is already stored.
    """
    if not mbid:
        return None
    if cached_only:
        entry = db.get_json_cache(f"lblisteners:{mbid}",
                                  max_age=db.resolve_max_age(db.FROM_SETTINGS, "hit"))
        return entry.get("value") if entry else None

    def fetch():
        data = _get(f"{LB_BASE}/stats/artist/{mbid}/listeners")
        payload = data.get("payload") if isinstance(data, dict) else None
        if not isinstance(payload, dict):
            return None
        return {"listeners": payload.get("total_user_count") or 0,
                "plays": payload.get("total_listen_count") or 0}
    return _cached(f"lblisteners:{mbid}", fetch)


def similar_artists(mbid, limit=20):
    """Artists like this one: [{mbid, name, score}], best first.

    [] when ListenBrainz has no data (HTTP 200 with an empty list). None when
    it couldn't answer, which includes a 400 if the algorithm string stops
    being accepted.
    """
    if not mbid:
        return None

    def fetch():
        data = _get(f"{LABS_BASE}/similar-artists/json",
                    {"artist_mbids": mbid, "algorithm": SIMILAR_ALGORITHM})
        if not isinstance(data, list):
            return None
        rows = sorted(data, key=lambda r: r.get("score") or 0, reverse=True)
        return [{"mbid": r.get("artist_mbid"), "name": r.get("name"),
                 "score": r.get("score") or 0}
                for r in rows if r.get("name")]
    found = _cached(f"lbsim:{mbid}", fetch)
    return found[:limit] if found is not None else None


def user_top_artists(username, period="overall", count=50):
    """A user's top artists for a Last.fm-style *period*:
    [{name, mbid, plays}], busiest first. [] when the user has none.

    STATS_NOT_READY for HTTP 204 (ListenBrainz hasn't calculated the stats
    yet); None when it couldn't answer. Neither is cached.
    """
    if not username:
        return None
    rng = RANGES.get(period, period)
    data = _get(f"{LB_BASE}/stats/user/{quote(username, safe="")}/artists",
                {"range": rng, "count": count})
    if data is _NO_CONTENT:
        return STATS_NOT_READY
    payload = data.get("payload") if isinstance(data, dict) else None
    if not isinstance(payload, dict):
        return None
    return [{"name": a.get("artist_name"), "mbid": a.get("artist_mbid"),
             "plays": a.get("listen_count") or 0}
            for a in payload.get("artists") or [] if a.get("artist_name")]
