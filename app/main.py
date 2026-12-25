"""Flask application: pages and JSON API for Simple Music Tracker."""


import gzip
import logging
import os
import threading

from werkzeug.exceptions import HTTPException, NotFound
from flask import (
    Flask,
    abort,
    jsonify,
    request,
    send_file,
)

from . import (
    access,
    artcache,
    db,
    dbhealth,
    gaps,
    ratelimit,
    scheduler,
    setup,
    similar_enrich,
    similar_scan,
    tracker,
)
# Importing the plugin packages registers their plugins with the registry above:
# discovery (Last.fm, Metacritic, ...) and library (filesystem, Subsonic, ...).
# discovery is also used directly for its shared item normaliser.
from .plugins import library  # noqa: F401 - registers library plugins
from .plugins import downloader  # noqa: F401 - registers download clients (and its client lookup)
from .plugins import solver  # noqa: F401 - registers challenge solvers
from .plugins import notifier  # noqa: F401 - registers notification services
from . import log

log.setup()
app = Flask(__name__)
# Largest request body accepted (a backup ZIP being imported is the big one).
app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("SMT_MAX_UPLOAD_MB", "512")) * 1024 * 1024
access.trust_proxies(app)
access.register(app)


@app.before_request
def _object_bodies_only():
    """Routes read JSON bodies with .get(), so refuse a list, string or number."""
    if not (request.path.startswith("/api/") and request.is_json):
        return None
    body = request.get_json(silent=True)
    if body is None or isinstance(body, dict):
        return None
    return jsonify({"error": "expected a JSON object"}), 400


def _only_the_spa_matches():
    """True when nothing but the SPA catch-all serves this path."""
    try:
        endpoint, _ = app.url_map.bind_to_environ(request.environ).match(method="GET")
    except HTTPException:
        return False
    return endpoint == "serve_spa"


@app.errorhandler(Exception)
def _unhandled(exc):
    """Log any error a route didn't handle; API callers get JSON, not a page.

    Aborts (404, 401, 413, ...) keep their status, and pass through as they
    are outside the API.
    """
    api = request.path.startswith("/api/")
    if isinstance(exc, HTTPException):
        if not api or (exc.code or 0) < 400:
            return exc
        # The catch-all only takes GET, so posting to a path that doesn't
        # exist looks like a wrong method rather than a missing one.
        if exc.code == 405 and _only_the_spa_matches():
            exc = NotFound()
        resp = jsonify({"error": exc.name.lower()})
        resp.status_code = exc.code
        # Keep what the error says in headers (Allow on a 405, Retry-After).
        for name, value in exc.get_headers():
            if name.lower() != "content-type":
                resp.headers.add(name, value)
        return resp
    logging.getLogger(__name__).error(
        "%s %s failed", request.method, request.path, exc_info=exc)
    if api:
        return jsonify({"error": "internal error"}), 500
    return "Internal Server Error", 500

@app.errorhandler(ratelimit.Throttled)
def _throttled(exc):
    """A service is busy: ask the caller to try again, rather than fail."""
    wait = max(int(exc.wait), 1)
    resp = jsonify({"error": f"{exc.host} is busy. Try again in {wait} seconds."})
    resp.status_code = 503
    resp.headers["Retry-After"] = str(wait)
    return resp


# Before anything reads or writes it: a damaged cache table would break the
# migrations below, and is repaired here.
try:
    dbhealth.startup()
except Exception:  # noqa: BLE001 - a failed check must not stop the app
    log.caught("database check failed")

# Initialise database and start the background scheduler at import time so it
# works under any WSGI server as well as the built-in dev server.
db.init_db()
# A new install prints its setup code (app/setup.py) where its owner looks.
setup.announce()
# SMT_NO_BACKGROUND=1 (the test suite) imports the app without the scheduler,
# the refresh worker or any warm-up thread: tests drive those directly.
if os.environ.get("SMT_NO_BACKGROUND") != "1":
    tracker.start_worker()
    scheduler.start()
    # Pick a similar-artist library scan (and genre lookup) back up if a
    # restart killed one mid-run.
    similar_scan.maybe_resume()
    similar_enrich.maybe_resume()
    # Build the missing/incomplete table in the background if it's stale, so
    # the first visit to the Missing page doesn't pay for it.
    gaps.rebuild_async()
    # Releases saved before secondary types were stored get them from the
    # cached discographies, rather than waiting for each artist's refresh.
    threading.Thread(target=tracker.backfill_secondary_types, daemon=True).start()
    # Same for artwork: a page of fifty artists shouldn't mean fifty downloads
    # happening while someone waits.
    artcache.start()


# --- routes -----------------------------------------------------------------
# Each area's routes live in a blueprint under app/routes/; this file keeps
# the app itself, the hooks every response goes through, and the SPA.
from .routes import (  # noqa: E402 - the app above must exist first
    albums as _albums_routes,
    artists as _artists_routes,
    auth as _auth_routes,
    artists_add as _artists_add_routes,
    backup as _backup_routes,
    discography as _discography_routes,
    discover as _discover_routes,
    library as _library_routes,
    media as _media_routes,
    oidc as _oidc_routes,
    plugins as _plugins_routes,
    settings as _settings_routes,
    setup as _setup_routes,
    upcoming as _upcoming_routes,
)

for _routes in (_albums_routes, _artists_routes, _auth_routes, _artists_add_routes, _backup_routes, _discography_routes,
                _discover_routes, _library_routes, _media_routes, _oidc_routes, _plugins_routes,
                _settings_routes, _setup_routes, _upcoming_routes):
    app.register_blueprint(_routes.bp)

# Older imports reach these through main (the test suite among them).
from .discover_feed import _merge_discover_items, discover_feed  # noqa: E402,F401
from .routes.discover import _drop_credit_owned  # noqa: E402,F401
from .upcoming import upcoming_between  # noqa: E402,F401


# --- response compression ---------------------------------------------------

# Nothing sits in front of the app (gunicorn serves it directly), so JSON is
# compressed here or not at all. The artist list is ~2MB uncompressed and ~190KB
# gzipped, which dominates the time to paint the Artists/Following pages.
# Level 1 is deliberate: it gets within a few percent of level 6 on this kind of
# repetitive JSON for a quarter of the CPU.
_GZIP_LEVEL = 1
_GZIP_MIN_BYTES = 1024
_GZIP_TYPES = {"application/json", "application/javascript", "text/javascript",
               "image/svg+xml"}


def _compressible(resp):
    mimetype = resp.mimetype or ""
    return mimetype.startswith("text/") or mimetype in _GZIP_TYPES


@app.after_request
def _gzip_response(resp):
    """Gzip text/JSON responses the client accepts compressed."""
    if "gzip" not in (request.headers.get("Accept-Encoding") or "").lower():
        return resp
    if resp.status_code < 200 or resp.status_code >= 300 or resp.headers.get("Content-Encoding"):
        return resp
    if not _compressible(resp):
        return resp
    # send_file streams by default; reading it in is fine for the SPA bundle and
    # is what lets it be compressed at all.
    if resp.direct_passthrough:
        if (resp.content_length or 0) > 8 * 1024 * 1024:
            return resp
        resp.direct_passthrough = False
    data = resp.get_data()
    if len(data) < _GZIP_MIN_BYTES:
        return resp
    resp.set_data(gzip.compress(data, _GZIP_LEVEL))
    resp.headers["Content-Encoding"] = "gzip"
    # The compressed body is another byte-for-byte representation of the
    # same thing, so an ETag on it can only be a weak one.
    tag, weak = resp.get_etag()
    if tag and not weak:
        resp.set_etag(tag, weak=True)
    resp.headers["Content-Length"] = str(len(resp.get_data()))
    resp.headers.add("Vary", "Accept-Encoding")
    return resp


@app.after_request
def _static_cache_headers(resp):
    """Cache Vite's hashed bundles forever; never cache the SPA shell.

    Asset filenames carry a content hash, so a new build means a new URL --
    while index.html must be re-checked every load or it would keep pointing at
    the bundle from the previous build.
    """
    path = request.path
    if path.startswith("/static/spa/assets/"):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif path == "/" or (resp.mimetype == "text/html" and not path.startswith("/api/")):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


# --- PWA assets -------------------------------------------------------------

@app.route("/manifest.webmanifest")
def manifest():
    return app.send_static_file("manifest.webmanifest")


@app.route("/sw.js")
def service_worker():
    # Served from root scope so it can control the whole app.
    response = app.send_static_file("sw.js")
    response.headers["Cache-Control"] = "no-cache"
    return response


# --- React single-page app --------------------------------------------------

SPA_DIR = os.path.join(app.static_folder, "spa")


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_spa(path):
    """Serve the built React app for every non-API route.

    The client-side router (React Router) handles /artists, /artist/<id>,
    /album, /settings, etc. API calls (/api/*) and other explicit routes are
    matched first by Werkzeug, so they never reach this catch-all.
    """
    if path.startswith("api/"):
        abort(404)
    index = os.path.join(SPA_DIR, "index.html")
    if not os.path.exists(index):
        return (
            "React app not built. Run `npm install && npm run build` in frontend/.",
            503,
        )
    return send_file(index)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    # Every interface by default (this is a self-hosted app on a home network);
    # HOST=127.0.0.1 keeps it to this machine.
    host = os.environ.get("HOST") or "0.0.0.0"
    debug = os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true", "yes", "on")
    app.run(host=host, port=port, debug=debug)
