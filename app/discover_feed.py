"""The merged Discover feed: per-source caches, background refreshes, merging."""

import threading
import time
from datetime import date, timedelta


from . import (
    db,
    foryou,
    names,
    plugins,
)
from .plugins import discovery
from .plugins.discovery.common import recently_attempted
from .log import caught


# New-release discovery sources are plugins (app/plugins/discovery). Each knows
# its label, whether it's configured, and how to fetch (items, cached). Adding a
# plugin module there makes it appear on the Discover page automatically.
def _discover_plugins():
    return plugins.get_plugins("discovery")


def _drop_non_artists(items):
    """Remove compilation credits ("Various Artists") from a feed."""
    return [it for it in items if not db.is_non_artist(it.get("artist"))]


def _flag_known_artists(items):
    """Annotate each item with in_library / following / owned flags and the
    artist id, so the frontend can link known artists to their own page and
    filter out releases the library already has."""
    names = {(it.get("artist") or "").lower() for it in items if it.get("artist")}
    if not names:
        return
    conn = db.get_connection()
    try:
        rows = db.artists_by_name(conn, names, "id, subscription, genres")
        known = {name: (r["id"], r["subscription"]) for name, r in rows.items()}
        # The artist's own genre tags: kept on the row when there is one, else
        # whatever the suggested-artist lookup cached (the pre-load job fills
        # that in for this month's releases).
        artist_genres = {name: db.parse_genres(r["genres"]) for name, r in rows.items()}
        # Which of those artists' albums the library already holds, by title key
        # and by release-group mbid (set when the library source tagged one).
        owned_keys = set()
        owned_mbids = set()
        if known:
            ids = [aid for aid, _ in known.values()]
            owned_rows = conn.execute(
                f"SELECT artist_id, album_key, rg_mbid FROM owned_albums "
                f"WHERE artist_id IN ({','.join('?' for _ in ids)})",
                ids,
            ).fetchall()
            for r in owned_rows:
                owned_keys.add((r["artist_id"], r["album_key"]))
                if r["rg_mbid"]:
                    owned_mbids.add(r["rg_mbid"])
    finally:
        conn.close()
    missing = [n for n in names if not artist_genres.get(n)]
    for key, entry in db.get_json_cache_many([f"simartinfo:{n}" for n in missing]).items():
        artist_genres[key[len("simartinfo:"):]] = (entry or {}).get("genres") or []
    for it in items:
        it["artist_genres"] = artist_genres.get((it.get("artist") or "").lower()) or []
        aid, sub = known.get((it.get("artist") or "").lower(), (None, None))
        it["artist_id"] = aid
        it["in_library"] = sub is not None
        it["following"] = sub in ("subscribed", "notify")
        # Distinguished from "following" so the feed can show which artists
        # actually announce themselves, rather than a bell that means nothing
        # until you press it.
        it["notify"] = sub == "notify"
        it["owned"] = bool(
            (it.get("mbid") and it["mbid"] in owned_mbids)
            or (aid and (aid, db.owned_album_key(it.get("album"))) in owned_keys)
        )


# Background Discover refreshes. Scraping (especially Metacritic, which enriches
# every release via MusicBrainz at 1 req/sec) takes minutes, so it must never run
# inside a request - that would hang the page. Instead we serve whatever is in the
# DB cache immediately and refresh in a daemon thread; the page polls until done.
_discover_jobs = {}     # source key -> running Thread
_discover_errors = {}   # source key -> last error string (or None)
_discover_jobs_lock = threading.Lock()


def clear_errors():
    """Forget old source errors (a restore may have changed their settings)."""
    with _discover_jobs_lock:
        _discover_errors.clear()


def _months_ago(months):
    """Date *months* whole months before today (day clamped to the month length)."""
    today = date.today()
    idx = today.year * 12 + (today.month - 1) - months
    y, m = divmod(idx, 12)
    m += 1
    nxt = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
    last_day = (nxt - timedelta(days=1)).day
    return date(y, m, min(today.day, last_day))


def _discover_history_months():
    try:
        return max(int(db.get_setting("discover_history_months") or 3), 0)
    except (TypeError, ValueError):
        return 3


def _discover_ttl_seconds():
    try:
        return max(float(db.get_setting("discover_refresh_hours") or 24), 1) * 3600
    except (TypeError, ValueError):
        return 24 * 3600


def _is_refreshing(key):
    job = _discover_jobs.get(key)
    return job is not None and job.is_alive()


def _kick_refresh(key, plugin):
    """Start a background scrape for *plugin* unless one is already running."""
    with _discover_jobs_lock:
        if _is_refreshing(key):
            return

        def worker():
            try:
                plugin.fetch(force=True)
                _discover_errors[key] = None
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI instead
                caught("surfaced to the UI instead")
                _discover_errors[key] = str(exc)

        thread = threading.Thread(target=worker, daemon=True)
        _discover_jobs[key] = thread
        thread.start()


def _merge_discover_items(items):
    """Collapse the same album seen from multiple sources into one row.

    Keyed by (artist, album), ignoring case, accents and punctuation. The
    merged row keeps every
    source in a `sources` list (so the agenda can show both tags) and fills any
    missing image/genres/date/context/mbid from whichever source has them.
    Items lacking an artist or album are never merged.
    """
    merged = []
    by_key = {}

    def folded(text):
        # Spelling-only differences don't make a second album: "Nature's
        # Pill" from one source and "Nature\u2019s Pill" from another are the
        # same record. names.tokens folds case, accents and apostrophes; a
        # name that's all punctuation ("!!!") keeps its plain lowercase form.
        text = (text or "").strip()
        return " ".join(names.tokens(text)) or text.lower()

    for it in items:
        # A KEXP session kept from before sessions were titled by their top
        # song (see plugins/discovery/kexp.py): the fresh row replaces it.
        if it.get("source") == "kexp" and (it.get("album") or "").strip().lower().startswith("live on kexp"):
            continue
        artist = folded(it.get("artist"))
        album = folded(it.get("album"))
        src = {"key": it.get("source"), "label": it.get("source_label"),
               "url": it.get("album_url") or None}
        key = (artist, album) if artist and album else None
        existing = by_key.get(key) if key else None
        if existing is None:
            row = dict(it)
            row["sources"] = [src]
            merged.append(row)
            if key:
                by_key[key] = row
            continue
        # Same album from another source: record the tag and backfill blanks.
        known = next((x for x in existing["sources"] if x["key"] == src["key"]), None)
        if known is None:
            existing["sources"].append(src)
        elif not known.get("url") and src["url"]:
            known["url"] = src["url"]
        for field in ("image", "context", "context_artists", "mbid",
                      "artist_url", "album_url"):
            if not existing.get(field) and it.get(field):
                existing[field] = it[field]
        if not existing.get("genres") and it.get("genres"):
            existing["genres"] = it["genres"]
        # Every song any source named, once each.
        named = {(s.get("title") or "").lower() for s in existing.get("songs") or []}
        for song in it.get("songs") or []:
            if (song.get("title") or "").lower() not in named:
                existing["songs"] = [*(existing.get("songs") or []), song]
                named.add(song["title"].lower())
        # Keep the earliest known release date.
        nd = it.get("normalized_date")
        if nd and (not existing.get("normalized_date") or nd < existing["normalized_date"]):
            existing["normalized_date"] = nd
    return _group_blog_posts(merged, folded)


def _group_blog_posts(rows, folded):
    """One row per artist per day for songs only Hype Machine has.

    A blog often posts several songs from one record the same day, and when
    no catalogue knows the record yet each song arrives as its own "album" --
    the same artist three times in a row. Those fold into the first row: every
    song kept (so play runs through them all), the context naming them.
    """
    out = []
    first = {}
    for row in rows:
        keys = {s.get("key") for s in row.get("sources") or []}
        artist = folded(row.get("artist"))
        when = row.get("normalized_date")
        if keys != {"hypem"} or not artist or not when:
            out.append(row)
            continue
        lead = first.get((artist, when))
        if lead is None:
            first[(artist, when)] = row
            out.append(row)
            continue
        named = {(s.get("title") or "").lower() for s in lead.get("songs") or []}
        for song in row.get("songs") or []:
            if (song.get("title") or "").lower() not in named:
                lead["songs"] = [*(lead.get("songs") or []), song]
                named.add((song.get("title") or "").lower())
        if not lead.get("image") and row.get("image"):
            lead["image"] = row["image"]
    for lead in first.values():
        songs = lead.get("songs") or []
        if len(songs) > 1:
            titles = [f"\u201c{s.get('title')}\u201d" for s in songs]
            listed = ", ".join(titles[:-1]) + " and " + titles[-1]
            by = (lead.get("context") or "").split(" posted by ", 1)
            lead["context"] = f"{listed} posted by {by[1]}" if len(by) == 2 else f"{listed} posted"
    return out


# The built feed, kept until something it's made of changes: every page asks
# for it (the unseen badge) and it takes a while to merge and rank.
_built = {"key": None, "items": []}
_built_lock = threading.Lock()
# Settings that change what's in the feed or how it's ranked.
_FEED_SETTINGS = ("discover_history_months", "discover_source", "lastfm_username",
                  "lastfm_api_key", "listenbrainz_username")


def forget_built():
    """Drop the built feed (a restore replaced what it was made from)."""
    with _built_lock:
        _built.update(key=None, items=[])


def discover_feed(refresh=None, kick=True):
    """(sources, items): the merged Discover feed, as the page shows it.

    Served from the stored scrapes. With *kick* a stale source (or the one
    *refresh* names, or all of them for "all"/"1") is re-scraped in the
    background; the pre-load job reads the feed without starting any.
    """
    refresh_all = refresh in ("all", "1")
    ttl = _discover_ttl_seconds()
    sources = []
    stamps = db.discover_cache_stamps()
    configured = []   # (key, label, fetched_at) of the sources in the feed
    for plugin in _discover_plugins():
        key = plugin.key
        entry = {"key": key, "label": plugin.display_label(), "configured": plugin.configured(),
                 "count": 0, "error": _discover_errors.get(key)}
        if entry["configured"]:
            fetched_at, count = stamps.get(key, (None, 0))
            # Not stale again straight after an attempt that got nothing, or
            # each poll of the page would start another.
            stale = ((not fetched_at) or (not count) or (time.time() - fetched_at > ttl)) \
                and not recently_attempted(key)
            if kick and (refresh_all or refresh == key or stale):
                _kick_refresh(key, plugin)
            entry["count"] = count
            entry["fetched_at"] = fetched_at
            entry["stale"] = stale
            entry["refreshing"] = _is_refreshing(key)
            configured.append((key, plugin.label, fetched_at))
        sources.append(entry)
    return sources, _feed_items(tuple(configured))


def _feed_items(configured):
    """The merged, ranked rows for these sources, built once per change.

    Callers get their own dicts, so nothing they set sticks to the cache.
    """
    with _built_lock:
        # Read before building: a change made meanwhile rebuilds next time.
        key = (db.DB_PATH, configured, db.feed_generation(), date.today(),
               tuple(db.get_setting(k) for k in _FEED_SETTINGS))
        if _built["key"] != key:
            _built.update(key=key, items=_build(configured))
        return [dict(it) for it in _built["items"]]


def _build(configured):
    items = []
    for key, label, _fetched_at in configured:
        for it in db.get_discover_cache(key)[1]:
            # Normalise here too so rows cached before the schema existed
            # (or by a sloppy plugin) still reach the merge layer consistent.
            tagged = discovery.normalize_item(it)
            tagged["source"] = key
            tagged["source_label"] = label
            items.append(tagged)

    # Fold in previously-discovered releases from the configured sources, so the
    # past `discover_history_months` of releases stay on the page after they drop
    # out of a source's live scrape. The merge below dedups against the live rows.
    months = _discover_history_months()
    if months:
        cutoff = _months_ago(months).isoformat()
        labels = {p.key: p.label for p in _discover_plugins()}
        hist_sources = [key for key, _label, _fetched_at in configured]
        for raw in db.get_discover_history(hist_sources, cutoff):
            tagged = discovery.normalize_item(raw)
            src = raw.get("source")
            tagged["source"] = src
            tagged["source_label"] = labels.get(src, src)
            items.append(tagged)

    items = _merge_discover_items(items)

    # Drop anything the user has ignored (whole artists or single releases).
    ign_artists, ign_albums = db.discover_ignore_sets()
    if ign_artists or ign_albums:
        def _ignored(it):
            a = (it.get("artist") or "").strip().lower()
            b = (it.get("album") or "").strip().lower()
            return a in ign_artists or (a, b) in ign_albums
        items = [it for it in items if not _ignored(it)]

    items = _drop_non_artists(items)
    _flag_known_artists(items)
    # Rank for "For you", and flag heard / saved / new / critic score.
    foryou.annotate(items)
    items.sort(key=lambda r: r.get("normalized_date") or "9999")
    return items
