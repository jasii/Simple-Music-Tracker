"""Releases saved for later: the release-day reminder, and the optional grab.

Saving a release on Discover (or from the player) puts it on the wishlist
without following the artist. On the day it comes out, every notifier with the
"Wanted release out today" event ticked hears about it, and -- when switched on
under Settings > Discovery -- it's sent to the download client like a grab from
the album page. A reminder or grab that fails is tried again later.
"""

import json
import threading
import time
from datetime import date
from urllib.parse import urlencode

from . import db, digest
from .plugins import notifier
from .log import caught
from .redact import redact

AUTOGRAB_SETTING = "wishlist_autograb"
EVENT = "wishlist_release_day"
# Waits after the first, second, third failure; the last one repeats.
RETRY_DELAYS = (15 * 60, 3600, 6 * 3600, 24 * 3600)
MAX_ATTEMPTS = 10

_running = threading.Lock()


def autograb():
    return (db.get_setting(AUTOGRAB_SETTING) or "false").strip().lower() == "true"


def _album_link(item):
    base = digest.base_url()
    if not base:
        return None
    return base + "/album?" + urlencode({"artist": item["artist"], "title": item["album"]})


def _remind(item, sent):
    """Tell each subscribed notifier not in *sent* yet, adding those that take
    it. Returns what went wrong, or None."""
    errors = []
    for plugin in notifier.subscribers(EVENT):
        if plugin.key in sent:
            continue
        try:
            plugin.send(
                f"Out today: {item['artist']} - {item['album']}",
                "A release you saved for later is out.",
                url=_album_link(item),
                event=EVENT,
            )
        except Exception as exc:  # noqa: BLE001 - one bad service can't stop the rest
            caught("release-day reminder failed")
            errors.append(f"{plugin.label}: {exc}")
        else:
            sent.append(plugin.key)
    return "; ".join(errors) or None


def _fetch(item):
    """Grab a saved release. Returns what went wrong, or None."""
    # Local: grabber pulls in the download machinery.
    from . import grabber

    try:
        result = grabber.grab(item["artist"], item["album"], reason="auto")
    except Exception as exc:  # noqa: BLE001 - tried again later
        caught("release-day grab failed")
        return str(exc) or type(exc).__name__
    if result.get("sent") or result.get("skipped"):
        db.mark_wishlist(item["id"], grabbed_at=True)
        return None
    return result.get("error") or "not grabbed"


def _process(item):
    sent = json.loads(item.get("sent_targets") or "[]")
    errors = []
    if not item.get("notified_at"):
        error = _remind(item, sent)
        if error:
            errors.append(error)
        else:
            db.mark_wishlist(item["id"], notified_at=True)
    if autograb() and not item.get("grabbed_at"):
        error = _fetch(item)
        if error:
            errors.append(error)

    if not errors:
        db.set_wishlist_retry(item["id"], 0, None, None, sent)
        return
    attempts = item["attempts"] + 1
    again = None
    if attempts < MAX_ATTEMPTS:
        again = time.time() + RETRY_DELAYS[min(attempts, len(RETRY_DELAYS)) - 1]
    db.set_wishlist_retry(item["id"], attempts, again,
                          redact("; ".join(errors))[:500], sent)


def run_due():
    """Announce (and maybe grab) every saved release that's out, and retry what
    failed before. Returns how many were handled."""
    if not _running.acquire(blocking=False):
        return 0
    try:
        due = db.wishlist_due(date.today().isoformat(), time.time(), MAX_ATTEMPTS)
        for item in due:
            try:
                _process(item)
            except Exception:  # noqa: BLE001 - one bad row isn't the list
                caught("one bad row isn't the list")
        return len(due)
    finally:
        _running.release()


def prune_owned():
    """Drop Wanted albums the library now has. Returns the ones removed.

    Run after a library scan (and after marking an album owned by hand), with
    the same matching the artist page's owned checks use, so an album leaves
    Wanted exactly when it would show as owned there.
    """
    removed = []
    conn = db.get_connection()
    try:
        ids = {r["name"].lower(): r["id"] for r in conn.execute("SELECT id, name FROM artists")}
    finally:
        conn.close()
    indexes = {}
    for item in db.list_wishlist():
        aid = ids.get((item["artist"] or "").lower())
        if aid is None:
            continue
        if aid not in indexes:
            indexes[aid] = db.owned_index(aid)
        rows, links = indexes[aid]
        keys, _sources, _formats = db.match_owned(rows, links, item.get("mbid"), item["album"])
        if keys:
            db.remove_wishlist(item["id"])
            removed.append(item)
            notifier.notify(
                "wanted_found",
                f"Found: {item['artist']} - {item['album']}",
                "An album on your Wanted list is in your library now, so it came off the list.",
                url=_album_link(item),
            )
    return removed


def run_due_async():
    """run_due in a daemon thread: a grab can take a Soulseek search's time."""
    threading.Thread(target=run_due, daemon=True).start()
