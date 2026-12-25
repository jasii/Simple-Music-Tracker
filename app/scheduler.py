"""Background scheduler for periodic refreshes.

A single daemon thread wakes once a minute and runs two independent timers,
re-read from settings each tick so changes take effect without a restart:
- refreshing all subscribed artists (check_interval_hours), and
- re-scraping the Discover sources (discover_refresh_hours, e.g. once a day).
"""

import threading
import time
from datetime import date

from . import (auth, critics, db, dbhealth, digest, discover_feed, downloads, gaps,
               grabber, hype, maintenance, plugins, prewarm, scans, tracker, wishlist)
# Importing the discovery package registers its plugins with the registry.
from .plugins import discovery as _discovery  # noqa: F401
from .log import caught
from .redact import redact

_thread = None
_start_lock = threading.Lock()

# Last run of each periodic job, so the settings page can show what runs when
# instead of the user guessing from interval settings alone.
_tasks = {
    "artists": {"label": "Refresh followed artists", "setting": "check_interval_hours",
                "unit": "hours", "default": 12, "last": 0.0},
    "discover": {"label": "Re-scrape Discover sources", "setting": "discover_refresh_hours",
                 "unit": "hours", "default": 24, "last": 0.0},
    "prewarm": {"label": "Pre-load audio for this month's releases",
                "setting": "prewarm_audio_hours", "unit": "hours", "default": 24,
                "last": 0.0, "enabled_setting": "prewarm_audio_enabled"},
    "autograb": {"label": "Automatic grabbing", "setting": "autograb_interval_minutes",
                 "unit": "minutes", "default": 60, "last": 0.0,
                 "enabled_setting": "autograb_enabled"},
    "compact": {"label": "Compact database", "setting": None,
                "unit": "hours", "default": 24, "last": 0.0},
    "dbhealth": {"label": "Check and snapshot the database", "setting": None,
                 "unit": "hours", "default": 24, "last": 0.0},
    "webhooks": {"label": "Deliver due webhooks", "setting": None,
                 "unit": "minutes", "default": 1, "last": 0.0},
    "library_scan": {"label": "Scheduled library scans", "setting": None,
                     "unit": "minutes", "default": 1, "last": 0.0},
    "downloads": {"label": "Follow Soulseek downloads", "setting": None,
                  "unit": "minutes", "default": 1, "last": 0.0},
    "tracklists": {"label": "Fetch tracklists for the incomplete check",
                   "setting": None, "unit": "minutes", "default": 1, "last": 0.0},
    "wishlist": {"label": "Announce Wanted albums on their release day",
                 "setting": None, "unit": "minutes", "default": 1, "last": 0.0},
    # Weekly, at a set day and time (see digest.next_run).
    "digest": {"label": "Send the weekly Discover digest", "setting": None,
               "unit": "hours", "default": 168, "last": 0.0,
               "enabled_setting": "discover_digest_enabled"},
    # Weekly rather than every N hours, so its own next-run is reported
    # separately (see hype.schedule_state).
    "hype_playlist": {"label": "Rebuild the Get Hyped playlist",
                      "setting": None, "unit": "hours", "default": 168,
                      "enabled_setting": "hype_playlist_weekly", "last": 0.0},
}
_tasks_lock = threading.Lock()


def _ran(key):
    with _tasks_lock:
        _tasks[key]["last"] = time.time()


def get_tasks():
    """Each periodic job: interval, last and next run, and what went wrong."""
    now = time.time()
    out = []
    with _tasks_lock:
        snapshot = {k: dict(v) for k, v in _tasks.items()}
    for key, task in snapshot.items():
        if task["setting"]:
            interval = _hours(task["setting"], task["default"], 0) * 3600 \
                if task["unit"] == "hours" else \
                _minutes(task["setting"], task["default"], 0) * 60
        else:
            interval = task["default"] * (3600 if task["unit"] == "hours" else 60)
        enabled_setting = task.get("enabled_setting")
        active = True
        if enabled_setting:
            active = (db.get_setting(enabled_setting) or "false").strip().lower() == "true"
        last = task["last"] or None
        next_run = (last + interval) if last else (now + interval)
        # The weekly jobs run at a set day and time, not N hours after the last.
        slot = {"digest": digest.next_run, "hype_playlist": hype.next_run}.get(key)
        if slot:
            when = slot()
            if when:
                next_run = when.timestamp()
        out.append({
            "key": key,
            "label": task["label"],
            "active": active,
            "interval_seconds": int(interval),
            "last_run": last,
            "next_run": next_run,
            "last_error": task.get("last_error"),
        })
    return out


def _minutes(setting, default, floor):
    try:
        return max(float(db.get_setting(setting) or default), floor)
    except (TypeError, ValueError):
        return default


def _hours(setting, default, floor):
    try:
        return max(float(db.get_setting(setting) or default), floor)
    except (TypeError, ValueError):
        return default


def _guard(key, fn, state):
    """Run one job; whatever it raises stays with that job.

    A job returns False when there was nothing due, which leaves the error from
    its last real run on show.
    """
    try:
        if fn(state) is not False:
            _set_error(key, None)
    except Exception as exc:  # noqa: BLE001 - never let the scheduler thread die
        caught(f"scheduled job {key} failed")
        _set_error(key, redact(str(exc) or type(exc).__name__))


def _set_error(key, message):
    with _tasks_lock:
        _tasks[key]["last_error"] = message


def _due(state, key, interval):
    """True, and restart the clock, when *key* last ran *interval* seconds ago."""
    now = time.time()
    if now - state.get(key, 0.0) < interval:
        return False
    state[key] = now
    return True


def _refresh_artists(state):
    if not _due(state, "artists", _hours("check_interval_hours", 12, 0.25) * 3600):
        return False
    # Only the stale ones, oldest first, so a reboot resumes instead
    # of re-syncing every artist alphabetically from scratch.
    tracker.enqueue_all_subscribed(stale_only=True)
    _ran("artists")


def _refresh_discover(state):
    # Don't scrape Discover the instant we boot; the page fills it on demand and
    # the scheduler keeps it fresh on the configured cadence after that.
    state.setdefault("discover", state["started"])
    if not _due(state, "discover", _hours("discover_refresh_hours", 24, 1) * 3600):
        return False
    # Re-scrape every discovery source that's enabled and configured
    # (Last.fm needs a cookie; Metacritic is public). In their own threads,
    # shared with the page's refreshes, so a source is never scraped twice.
    _ran("discover")
    for plugin in plugins.get_plugins("discovery"):
        if plugin.configured():
            discover_feed._kick_refresh(plugin.key, plugin)
    # The critic scores the feed is ranked with, on the same cadence.
    critics.refresh_async()


def _prewarm(state):
    # Look up what this month's releases play from, so play is instant.
    # Its own thread: a first run is minutes of lookups, and the other jobs
    # (downloads, webhooks) can't wait that long.
    interval = _hours("prewarm_audio_hours", 24, 1) * 3600
    # The pre-load reads the stored scrapes, so it can go soon after boot --
    # but not in the same breath as everything else.
    state.setdefault("prewarm", state["started"] - interval + 600)
    if not _due(state, "prewarm", interval):
        return False
    if prewarm.enabled() and prewarm.start():
        _ran("prewarm")


def _scan_libraries(state):
    # Libraries re-scan on their own schedules. Enqueueing rather than
    # running means several falling due together queue up instead of
    # fighting over the database.
    scans.ensure_library_runners()
    for key in scans.due_libraries():
        scans.enqueue(key)
        _ran("library_scan")


def _autograb(state):
    # Only does anything when it's switched on, and the pass itself decides
    # what (if anything) is due.
    if not _due(state, "autograb", _minutes("autograb_interval_minutes", 60, 5) * 60):
        return False
    grabber.run_pass()
    _ran("autograb")


def _follow_downloads(state):
    # Soulseek downloads: fold in what slskd says, retry what failed.
    if downloads.poll().get("jobs"):
        _ran("downloads")


def _warm_tracklists(state):
    # A few of the tracklists the incomplete-album check is waiting on.
    # MusicBrainz allows one request a second; ten keeps the tick short.
    if gaps.warm_tracklists(limit=10):
        _ran("tracklists")


def _compact(state):
    # Once a day, truncate the WAL and reclaim free pages -- but only when
    # enough of the file is actually free (a VACUUM rewrites it, so it isn't
    # something to do on a whim). Also on the first tick: a database left
    # fragmented by a big purge shouldn't stay that way for another day.
    if not _due(state, "compact", 24 * 3600):
        return False
    auth.purge_expired()
    db.compact(min_free_ratio=0.25)
    _ran("compact")
    # Same daily pass: keep the image cache within its limit.
    maintenance.prune_art()


def _check_database(state):
    # Once per calendar day, so every date gets its snapshot.
    if date.today() == state.get("dbhealth"):
        return False
    state["dbhealth"] = date.today()
    try:
        dbhealth.check()
        _ran("dbhealth")
    finally:
        # A failed check mustn't cost the snapshot.
        dbhealth.snapshot()


def _announce_wanted(state):
    # Saved releases that came out: remind, and grab when that's on. Every
    # tick, so a retry goes out when it says it will.
    wishlist.run_due_async()
    _ran("wishlist")


def _send_digest(state):
    # The weekly Discover digest, when it's on and its slot has passed.
    if digest.run_if_due():
        _ran("digest")


def _rebuild_hype(state):
    # The weekly "Get Hyped" playlist, when it's switched on and its slot
    # has passed. The function decides; this only asks.
    if hype.run_if_due():
        _ran("hype_playlist")


def _send_webhooks(state):
    # Fire any 'notify' webhooks that have reached their trigger time.
    tracker.process_pending_webhooks()
    _ran("webhooks")


# Run in this order, once a minute.
_JOBS = (
    ("artists", _refresh_artists),
    ("discover", _refresh_discover),
    ("prewarm", _prewarm),
    ("library_scan", _scan_libraries),
    ("autograb", _autograb),
    ("downloads", _follow_downloads),
    ("tracklists", _warm_tracklists),
    ("compact", _compact),
    ("dbhealth", _check_database),
    ("wishlist", _announce_wanted),
    ("digest", _send_digest),
    ("hype_playlist", _rebuild_hype),
    ("webhooks", _send_webhooks),
)


def _tick(state):
    for key, fn in _JOBS:
        _guard(key, fn, state)


def _loop():
    # Small initial delay so the web server is up before the first heavy cycle.
    time.sleep(30)
    state = {"started": time.time()}
    while True:
        _tick(state)
        time.sleep(60)


def alive():
    return _thread is not None and _thread.is_alive()


def start():
    """Start the scheduler thread, or a new one if the last has died."""
    global _thread
    with _start_lock:
        if alive():
            return
        _thread = threading.Thread(target=_loop, daemon=True)
        _thread.start()
