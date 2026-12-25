"""Settings, health checks, caches, system info and the navigation config."""

from .. import __version__

import hashlib
import os
import secrets
import time
from urllib.parse import urlsplit

from flask import (
    Blueprint,
    jsonify,
    request,
)

from .. import (
    artwork,
    db,
    dbhealth,
    lastfm,
    listenbrainz,
    maintenance,
    plugins,
    scheduler,
    secrets_policy,
    settings_keys,
    topartists,
    webhooks,
)

bp = Blueprint("settings", __name__)

# When this process came up, reported on the settings page.
_STARTED_AT = time.time()


# --- navigation -------------------------------------------------------------

# key -> (endpoint, label). The key is also the value stored in settings.
PAGE_DEFS = {
    "artists": ("artists_page", "Artists"),
    "missing": ("missing_page", "Missing"),
    "following": ("subscriptions_page", "Following"),
    "upcoming": ("upcoming_page", "Upcoming"),
    "discover": ("discover_page", "Discover"),
    "ignored": ("ignored_page", "Ignored"),
    "settings": ("settings_page", "Settings"),
}
PAGE_KEYS = list(PAGE_DEFS)
DEFAULT_HOME = "upcoming"
_BAD_ADDRESS = "Enter the address as http://host or https://host, with an optional port and path."


def _ordered_subset(value, keys):
    """Return *value* (a comma string) ordered to valid *keys*, all present."""
    ordered = []
    for key in (value or "").split(","):
        key = key.strip()
        if key in keys and key not in ordered:
            ordered.append(key)
    for key in keys:
        if key not in ordered:
            ordered.append(key)
    return ordered


def _valid_address(value):
    """True for "http(s)://host[:port][/path]"."""
    if any(c.isspace() for c in value) or "?" in value or "#" in value:
        return False
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 - raises on a port that isn't a number
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname) and "@" not in parts.netloc


def normalize_nav_order(value):
    """Return a valid, de-duplicated page order with every page present."""
    return _ordered_subset(value, PAGE_KEYS)


@bp.route("/api/health/lastfm-user", methods=["GET", "POST"])
def api_health_lastfm_user():
    ok, message = lastfm.check_user()
    return jsonify({"ok": ok, "message": message})


@bp.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if request.method == "GET":
        out = secrets_policy.masked(db.get_all_settings())
        # Read-only status so Settings can say the Last.fm key needs Pro.
        out["lastfm_pro_required"] = lastfm.pro_required()
        return jsonify(out)

    payload = request.get_json(silent=True)
    if payload is None:
        payload = request.form.to_dict()
    # Notifications used to have its own name for the app's address.
    if "app_base_url" in payload:
        payload = dict(payload)
        old_address = payload.pop("app_base_url")
        payload.setdefault("base_url", old_address)
    errors = {}
    allowed = settings_keys.writable()
    secret = secrets_policy.secret_keys()
    updated = {}
    writes = {}  # saved together after the loop
    for key, value in payload.items():
        # Subsonic connect: derive a salt+token from the password and store those
        # instead -- the password itself is never persisted. Blank = keep current.
        if key == "subsonic_password":
            pwd = (value or "").strip()
            if pwd:
                salt = secrets.token_hex(8)
                token = hashlib.md5((pwd + salt).encode("utf-8")).hexdigest()  # noqa: S324 - the Subsonic auth scheme is md5(password + salt)
                writes.update(subsonic_salt=salt, subsonic_token=token)
                updated["subsonic_connected"] = True
            continue
        # Plex token is write-to-keep: a blank submit leaves the current token
        # intact instead of wiping a working connection.
        if key == "plex_token" and not (value or "").strip():
            continue
        if key not in allowed:
            continue
        if key in secret:
            # Secrets come back from GET blank, so a blank submit means
            # "keep what's stored"; CLEAR empties it on purpose.
            if value is None or not str(value).strip():
                continue
            if value == secrets_policy.CLEAR:
                value = ""
        if key == "default_monitor_types":
            value = db.normalize_monitor_types(value)
        elif key == "discography_autohide":
            value = ",".join(db.clean_types(value))
        elif key == "base_url":
            value = str(value or "").strip().rstrip("/")
            if value and not _valid_address(value):
                errors[key] = _BAD_ADDRESS
                continue
        elif key == "nav_order":
            value = ",".join(normalize_nav_order(value))
        elif key == "nav_hidden":
            value = ",".join([k.strip() for k in str(value).split(",") if k.strip() in PAGE_DEFS])
        elif key in ("prefer_album_artist", "discover_lastfm_enabled",
                     "discover_metacritic_enabled", "hide_page_descriptions", "cache_images",
                     "library_filesystem_enabled", "library_subsonic_enabled",
                     "library_plex_enabled") or (
                         key.endswith("_enabled") and
                         key.startswith(("library_", "discover_"))):
            value = "true" if str(value).lower() in ("true", "1", "on", "yes") else "false"
        elif key.startswith("library_") and key.endswith("_scan_hours"):
            try:
                hours = max(0.0, float(value))
                # Stored whole where possible: the picker's values are "0",
                # "24", "168" and a stored "24.0" would match none of them.
                value = str(int(hours)) if hours == int(hours) else str(hours)
            except (TypeError, ValueError):
                value = "0"
        elif key == "discover_refresh_hours":
            try:
                value = str(max(int(float(value)), 1))
            except (TypeError, ValueError):
                value = "24"
        elif key == "art_cache_max_mb":
            try:
                value = str(max(int(float(value)), 0))
            except (TypeError, ValueError):
                value = "2048"
        elif key == "db_snapshots_keep":
            try:
                value = str(max(int(float(value)), 0))
            except (TypeError, ValueError):
                value = str(dbhealth.DEFAULT_KEEP)
        elif key == "discover_enrich_workers":
            try:
                value = str(min(max(int(float(value)), 1), 16))
            except (TypeError, ValueError):
                value = "8"
        elif key == "webhook_trigger":
            value = "before_release" if value == "before_release" else "discovery"
        elif key == "webhook_lead_value":
            try:
                value = str(max(int(float(value)), 0))
            except (TypeError, ValueError):
                value = "0"
        elif key == "webhook_lead_unit":
            value = value if value in ("hours", "days", "weeks") else "days"
        elif key == "musicbrainz_rate_limit_ms":
            # Clamp to >= 1000ms so we never undercut MusicBrainz's 1 req/sec.
            try:
                value = str(max(int(float(value)), 1000))
            except (TypeError, ValueError):
                value = "1100"
        writes[key] = str(value)
        updated[key] = value
    db.set_settings(writes)
    if "lastfm_api_key" in writes:
        # A new key may have Pro; let lookups try again.
        lastfm._set_pro_required(False)
    return jsonify({"updated": updated, **({"errors": errors} if errors else {})})


@bp.route("/api/webhook/test", methods=["POST"])
def api_webhook_test():
    ok, message = webhooks.send_test()
    return jsonify({"ok": ok, "message": message})


@bp.route("/api/health/lastfm-key", methods=["GET", "POST"])
def api_health_lastfm_key():
    ok, message = lastfm.check_api_key()
    return jsonify({"ok": ok, "message": message,
                    "pro_required": lastfm.pro_required()})


@bp.route("/api/health/listenbrainz-user", methods=["GET", "POST"])
def api_health_listenbrainz_user():
    user = topartists.lb_username()
    if not user:
        return jsonify({"ok": False, "message": "No ListenBrainz username set."})
    data = listenbrainz.user_top_artists(user, "overall", 5)
    if data == listenbrainz.STATS_NOT_READY:
        return jsonify({"ok": True, "message": (
            f"Found {user}, but ListenBrainz hasn't calculated their stats yet.")})
    if data is None:
        return jsonify({"ok": False, "message": (
            f"Couldn't read '{user}' (is the name right, or is ListenBrainz down?).")})
    if not data:
        return jsonify({"ok": False, "message": f"No listens found for '{user}'."})
    return jsonify({"ok": True, "message": (
        f"OK - {user} listens to {data[0]['name']} most.")})


@bp.route("/api/health/lastfm-cookie", methods=["GET", "POST"])
def api_health_lastfm_cookie():
    plugin = plugins.get_plugin("discovery", "lastfm")
    result = plugin.check() if plugin else None
    ok, message = result if result else (False, "Last.fm plugin unavailable.")
    return jsonify({"ok": ok, "message": message})


@bp.route("/api/cache/stats")
def api_cache_stats():
    """Cache sizes split into kept (followed) vs. stale (unfollowed) bytes."""
    return jsonify(maintenance.cache_stats())


@bp.route("/api/cache/purge", methods=["POST"])
def api_cache_purge():
    """Delete cached data for artists no longer followed. Returns bytes freed."""
    result = maintenance.purge_stale()
    # A purge is what leaves the file full of free pages; reclaim them when it
    # made a real dent (cheap: seconds at most, and only after a big delete).
    result["compact"] = db.compact(min_free_ratio=0.25)
    return jsonify(result)


@bp.route("/api/db/compact", methods=["POST"])
def api_db_compact():
    """Checkpoint the WAL and VACUUM the database. Returns bytes freed."""
    return jsonify(db.compact())


@bp.route("/api/system")
def api_system():
    """Version, environment and what the scheduler is going to do next.

    Feeds the settings page's Help & Info pane -- the things you want when
    something looks wrong and you're about to file a bug against yourself.
    """
    import platform
    import sqlite3 as _sqlite3
    import sys

    conn = db.get_connection()
    try:
        counts = {
            "artists": conn.execute("SELECT COUNT(*) c FROM artists").fetchone()["c"],
            "following": conn.execute(
                "SELECT COUNT(*) c FROM artists WHERE subscription IN "
                "('subscribed', 'notify')").fetchone()["c"],
            "releases": conn.execute("SELECT COUNT(*) c FROM releases").fetchone()["c"],
            "owned_albums": conn.execute("SELECT COUNT(*) c FROM owned_albums").fetchone()["c"],
        }
    finally:
        conn.close()

    # Owned albums come from several sources at once (a folder, a Plex server,
    # a Navidrome server); the totals mean more with them named.
    libraries = []
    for plugin in plugins.get_plugins("library"):
        if not plugin.configured():
            continue
        stats = db.library_stats(plugin.key)
        libraries.append({
            "key": plugin.key,
            "label": plugin.display_label(),
            "scan_interval_hours": plugin.scan_interval_hours(),
            "artists": stats["artists"],
            "albums": stats["albums"],
            "tracks": stats["tracks"],
            "last_scanned": stats["last_scanned"],
        })

    return jsonify({
        "version": __version__,
        "libraries": libraries,
        "python": sys.version.split()[0],
        "sqlite": _sqlite3.sqlite_version,
        "platform": platform.platform(),
        "database_path": os.path.abspath(db.DB_PATH),
        "database_bytes": db.db_size_bytes(),
        "database_health": dbhealth.status(),
        "artwork_path": os.path.abspath(artwork.art_dir()),
        "music_directory": db.get_setting("music_directory"),
        "timezone": time.strftime("%Z (UTC%z)"),
        "started_at": _STARTED_AT,
        "counts": counts,
        "tasks": scheduler.get_tasks(),
        "links": {
            "source": "https://github.com/jasii/Simple-Music-Tracker",
            "musicbrainz": "https://musicbrainz.org",
            "lastfm": "https://www.last.fm",
        },
    })


@bp.route("/api/health")
def api_health():
    return jsonify({"status": "ok", "scheduler_alive": scheduler.alive()})


# Client-side router needs the page paths each endpoint maps to.
ENDPOINT_PATHS = {
    "artists_page": "/artists",
    "missing_page": "/missing",
    "subscriptions_page": "/following",
    "upcoming_page": "/upcoming",
    "discover_page": "/discover",
    "ignored_page": "/ignored",
    "settings_page": "/settings",
}


@bp.route("/api/nav")
def api_nav():
    """Bootstrap config for the SPA: ordered nav items, home page, theme.

    Reuses normalize_nav_order so the navigation honours the same Settings
    (nav_order / nav_hidden) the server templates used to.
    """
    order = normalize_nav_order(db.get_setting("nav_order"))
    hidden_keys = set((db.get_setting("nav_hidden") or "").split(","))
    home_key = order[0] if order else DEFAULT_HOME
    items = [
        {
            "key": k,
            "endpoint": PAGE_DEFS[k][0],
            "label": PAGE_DEFS[k][1],
            "path": ENDPOINT_PATHS[PAGE_DEFS[k][0]],
            "hidden": k in hidden_keys and k != "settings" and k != home_key,
        }
        for k in order
    ]
    return jsonify({
        "items": items,
        "home": home_key,
        "home_path": ENDPOINT_PATHS[PAGE_DEFS[home_key][0]],
        "default_theme": db.get_setting("default_theme") or "dark",
        "hide_page_descriptions": (db.get_setting("hide_page_descriptions") or "false") == "true",
        "default_webhook_template": webhooks.DEFAULT_TEMPLATE,
    })
