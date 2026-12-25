"""Background bulk lookup: genre tags for the suggested artists on Discover.

The Similar Artists ranking can hold thousands of names, and each one's tags
live behind a metadata lookup (Last.fm, by default). Fetching them row-by-row as the page is scrolled means the
genre filter only ever knows about what has been looked at, so this walks the
ranking top-down -- the artists similar to the most of your library first --
and fills the same week-long cache the page reads.

Politeness mirrors similar_scan: one artist at a time, a fixed pause between
lookups that actually hit the network, cached artists skipped for free, one run
at a time, manual start only.
"""

import time

from . import db, similar
from .jobs import Job
from .log import caught

# Pause between artists that had to be fetched (cache misses). Last.fm is
# forgiving; a second apart is plenty.
_ARTIST_GAP = 1.0
# json_cache key remembering an in-flight run (and its limit), so a restarted
# backend picks it back up instead of silently dropping it.
_ACTIVE_KEY = "simenrich:active"

_job = Job(done=0, total=0, fetched=0, skipped_cached=0, current="",
           message="")


def get_state():
    return _job.get_state()


def _configured():
    """True when some metadata source can answer artist lookups."""
    from .plugins import metadata as registry

    return bool(registry.sources("artist_genres"))


def _run(stop, limit, names=None):
    try:
        _enrich(stop, limit, names)
    finally:
        db.set_json_cache(_ACTIVE_KEY, {"running": False})


def _enrich(stop, limit, names):
    if not _configured():
        _job.set(message="No metadata source can look up genre tags.")
        return
    # Given names (the Discover feed's artists) or the suggestion ranking.
    if names is None:
        names = db.similar_artists_missing_genres(limit or None)
    _job.set(total=len(names))
    stopped = False
    for name in names:
        if stop.is_set():  # stopped from the UI
            stopped = True
            break
        # Someone may have loaded this artist's row (or created them) since
        # the list was built -- then the lookup is free.
        was_cached = similar.cached_info(name) is not None
        _job.set(current=name)
        try:
            similar.artist_info(name)
            if not was_cached:
                _job.add("fetched")
        except Exception:  # noqa: BLE001 - one bad artist must not kill the
            caught("one bad artist must not kill the")
            pass           # run; they're simply left without tags
        _job.add("done")
        if was_cached:
            _job.add("skipped_cached")
        else:
            time.sleep(_ARTIST_GAP)
    state = _job.get_state()
    _job.set(message=("Stopped" if stopped else "Done") +
             f": genres looked up for {state['fetched']} artists"
             f" ({state['done']} of {state['total']} checked).")


def start(limit=0, names=None):
    """Start the lookup in a daemon thread. Returns False if already running.

    *limit* caps how many artists this run covers (0 = the whole ranking).
    *names* looks up those artists instead of the ranking (Discover's
    New Releases); such a run isn't resumed after a restart.
    """
    def remember():
        if names is None:
            db.set_json_cache(_ACTIVE_KEY, {"running": True, "limit": limit})

    return _job.start(
        lambda stop: _run(stop, limit, names), failed="genre enrichment run failed",
        before=remember,
        done=0, total=0, fetched=0, skipped_cached=0, current="", message="")


def stop():
    """Ask a running lookup to stop after the current artist."""
    _job.stop()
    db.set_json_cache(_ACTIVE_KEY, {"running": False})


def maybe_resume():
    """Resume a run that a backend restart killed mid-way.

    Called once at app startup. Artists already looked up are skipped from the
    cache, so the resumed run picks up where the old one stopped.
    """
    entry = db.get_json_cache(_ACTIVE_KEY)
    if entry and entry.get("running") and _configured():
        start(entry.get("limit") or 0)
