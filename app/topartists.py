"""The user's most-played artists, from ListenBrainz or Last.fm.

Discover's "what you play" tab and the For-you ranking both read through
here, so neither cares which service the plays come from. The source is the
`discover_source` setting; left blank it follows what's set up: a
ListenBrainz username wins, else a Last.fm username (so installs that
already use Last.fm keep working), else ListenBrainz.

top_artists() always returns a Result: the artists plus a `state` that says
why the list may be empty, so the page can tell "ListenBrainz hasn't
calculated your stats yet" from "you've played nothing".
"""

from . import db, lastfm, listenbrainz

LISTENBRAINZ = "listenbrainz"
LASTFM = "lastfm"

# Result.state values.
OK = "ok"
NOT_CONFIGURED = "not_configured"
NOT_READY = "stats_not_ready"      # ListenBrainz answered 204
UNAVAILABLE = "unavailable"        # the service didn't answer; try again later
PRO_REQUIRED = "pro_required"      # Last.fm key without Pro

_PERIODS = set(listenbrainz.RANGES)


def lb_username():
    return (db.get_setting("listenbrainz_username") or "").strip()


def source():
    """Which service the top artists come from: "listenbrainz" or "lastfm"."""
    chosen = (db.get_setting("discover_source") or "").strip().lower()
    if chosen in (LISTENBRAINZ, LASTFM):
        return chosen
    if lb_username():
        return LISTENBRAINZ
    if lastfm.username():
        return LASTFM
    return LISTENBRAINZ


def username():
    return lb_username() if source() == LISTENBRAINZ else lastfm.username()


def configured():
    if source() == LISTENBRAINZ:
        return bool(lb_username())
    return bool(lastfm.username() and db.get_setting("lastfm_api_key"))


def _lb_key(user, period, limit):
    return f"lbuser:top:{user.lower()}:{period}:{limit}"


def cached_top_artists(period="overall", limit=1000):
    """top_artists as last stored, however old, without any network call.

    For code inside a page request (the For-you ranking). Empty when nothing
    is stored yet.
    """
    if source() == LASTFM:
        return lastfm.cached_top_artists(period, limit)
    user = lb_username()
    if not user:
        return []
    return db.get_json_cache(_lb_key(user, period, limit)) or []


def _from_listenbrainz(period, limit, max_age):
    user = lb_username()
    if not user:
        return [], NOT_CONFIGURED
    key = _lb_key(user, period, limit)
    cached = db.get_json_cache(key, max_age=db.resolve_max_age(max_age, "scrobble"))
    if cached is not None:
        return cached, OK
    data = listenbrainz.user_top_artists(user, period, count=limit)
    if data == listenbrainz.STATS_NOT_READY:
        return [], NOT_READY
    if data is None:
        return [], UNAVAILABLE
    artists = [{"name": a["name"], "mbid": a.get("mbid"), "playcount": a["plays"],
                "url": None, "image_url": None} for a in data]
    db.set_json_cache(key, artists)
    return artists, OK


def top_artists(period="overall", limit=200, max_age=db.FROM_SETTINGS):
    """{source, user, period, state, artists: [{name, playcount, url, image_url,
    mbid?}]}. *artists* is empty unless state is "ok"."""
    if period not in _PERIODS:
        period = "overall"
    limit = max(1, min(int(limit or 200), 1000))
    src = source()
    if src == LISTENBRAINZ:
        artists, state = _from_listenbrainz(period, limit, max_age)
    elif not configured():
        artists, state = [], NOT_CONFIGURED
    else:
        artists = lastfm.top_artists(period=period, limit=limit, max_age=max_age)
        state = OK
        if not artists and lastfm.pro_required():
            state = PRO_REQUIRED
    return {"source": src, "user": username(), "period": period,
            "state": state, "artists": artists}
