"""Who may use the app: the sign-in check every request goes through, a
cross-site check, a host-name check, and the headers every response gets.

Sign-in. What a request needs depends on the sign-in mode (app/auth.py):
nothing in mode ``none``; otherwise a session cookie (from signing in) or an
``Authorization: Bearer <token>`` header with ``SMT_AUTH_TOKEN`` or an API
token from Settings. API calls and ``/art`` without one get 401. Pages are
the single-page app's shell, which holds no data, so it is always served:
the app itself asks ``/api/auth/state`` and shows its sign-in page. A few
routes stay open: the sign-in routes themselves, static files,
``/api/health`` (for container health checks), and the calendar feed, which
has its own token in its URL because calendar apps can't sign in.

Cross-site check. A request that changes something (POST, PUT, PATCH,
DELETE) is refused with 403 when its ``Origin`` -- or, without one, its
``Referer`` -- names a different host than the one it was sent to. That
stops another website from making your browser change settings or delete
things here. Requests with neither header (curl, scripts, other servers)
are allowed: browsers always send ``Origin`` on these.

Host check. With no sign-in (mode ``none``) a web page could point its own
domain name at this server (DNS rebinding) and use the app as if it were on
the same site. So only addresses and local names are answered then, plus the
configured base address and the names in ``SMT_ALLOWED_HOSTS``.

Behind a reverse proxy, the address and host the browser used arrive in
``X-Forwarded-*`` headers, which anyone can send. They are believed only
when ``SMT_TRUSTED_PROXIES`` says how many proxies sit in front (see
``trust_proxies``); otherwise they are ignored.
"""

import ipaddress
import os
from urllib.parse import urlsplit

from flask import g, jsonify, request
from markupsafe import escape

from . import auth, db

_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_OPEN_PREFIXES = ("/static/", "/calendar/", "/auth/oidc/")
_OPEN_PATHS = {
    "/api/health", "/manifest.webmanifest", "/sw.js", "/favicon.ico",
    "/api/auth/state", "/api/auth/login", "/api/auth/logout",
}
# Open only while a new install is being set up (app/setup.py).
_SETUP_PREFIX = "/api/setup/"

# Names that only resolve on a home network, so no outside site can own one.
_LOCAL_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")

# Scripts only from the app itself (the YouTube player is a frame, not a
# script); styles may be inline because the UI libraries set them; covers and
# samples may come from any https server.
_CSP = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https:",
    "media-src 'self' blob: https:",
    "connect-src 'self'",
    "frame-src https://www.youtube.com https://www.youtube-nocookie.com",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))


def trust_proxies(app):
    """Believe X-Forwarded-For/-Proto/-Host from SMT_TRUSTED_PROXIES proxies."""
    try:
        count = max(0, int(os.environ.get("SMT_TRUSTED_PROXIES") or 0))
    except ValueError:
        count = 0
    if count:
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=count, x_proto=count, x_host=count)


def _open_route(path):
    return path in _OPEN_PATHS or path.startswith(_OPEN_PREFIXES)


def _host_of(value):
    try:
        return (urlsplit(value).netloc or "").lower()
    except ValueError:
        return ""


def _same_site():
    source = request.headers.get("Origin") or request.headers.get("Referer")
    if not source:
        return True
    if source == "null":
        return False
    # request.host is the proxy-reported host only when the proxy is trusted
    # (ProxyFix rewrites it); an untrusted X-Forwarded-Host is not consulted.
    return _host_of(source) == request.host.lower()


def _hostname(value):
    """The bare, lower-case host name in "host[:port]", or "" if unreadable."""
    try:
        return (urlsplit("//" + value).hostname or "").rstrip(".")
    except ValueError:
        return ""


def _host_allowed(name):
    extra = [h.strip() for h in (os.environ.get("SMT_ALLOWED_HOSTS") or "").split(",") if h.strip()]
    if "*" in extra:
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    if name and ("." not in name or name.endswith(_LOCAL_SUFFIXES)):
        return True
    configured = urlsplit(db.get_setting("base_url") or "").netloc
    return bool(name) and name in {_hostname(h) for h in [configured] + extra}


def _wrong_host(name):
    page = (
        "<!doctype html><meta charset=utf-8><title>Host not allowed</title>"
        "<h1>Host not allowed</h1>"
        f"<p>This app has no sign-in, so it does not answer to the name <b>{escape(name)}</b>.</p>"
        "<p>If that is its address, add the name to the <code>SMT_ALLOWED_HOSTS</code> "
        "environment variable (comma separated) and restart, or turn sign-in on.</p>"
    )
    return page, 421, {"Content-Type": "text/html; charset=utf-8"}


def safe_next(value):
    # Only a path on this site: "//evil.example" is another site.
    # Browsers drop tabs and newlines from URLs, so "/\t/evil.example" would
    # become "//evil.example": refuse control characters outright.
    if (value and value.startswith("/") and not value.startswith("//") and "\\" not in value
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        return value
    return "/"


_warned_shared_address = False


def _warn_shared_address(ip):
    """Say once that an unconfigured proxy makes every visitor look alike."""
    global _warned_shared_address
    if (_warned_shared_address or os.environ.get("SMT_TRUSTED_PROXIES")
            or not request.headers.get("X-Forwarded-For")):
        return
    try:
        private = ipaddress.ip_address(ip).is_private
    except ValueError:
        return
    if private:
        _warned_shared_address = True
        auth.log.warning(
            "X-Forwarded-For from %s is ignored, so all visitors through it share one "
            "address for the guessing limit; set SMT_TRUSTED_PROXIES if it is your proxy", ip)


def client_ip():
    ip = request.remote_addr or ""
    _warn_shared_address(ip)
    return ip


def cookie_name():
    # The __Host- prefix pins the cookie to this host and path, but browsers
    # only accept it over HTTPS.
    return auth.SECURE_COOKIE if request.is_secure else auth.COOKIE


def set_session_cookie(resp, raw, remember=True):
    resp.set_cookie(
        cookie_name(), raw, max_age=auth.REMEMBER_IDLE if remember else None,
        httponly=True, samesite="Lax", secure=request.is_secure, path="/",
    )


def clear_session_cookie(resp):
    for name in (auth.COOKIE, auth.SECURE_COOKIE):
        resp.delete_cookie(name, path="/", secure=name == auth.SECURE_COOKIE, httponly=True, samesite="Lax")


def _session():
    # Over HTTPS only the __Host- cookie: a plain one could have been planted
    # by another host on the same domain.
    raw = request.cookies.get(auth.SECURE_COOKIE)
    if not request.is_secure:
        raw = raw or request.cookies.get(auth.COOKIE)
    return auth.session_for(raw) if raw else None


def _bearer():
    """(ok, wait) for the request's bearer token.

    A valid token works while its address is limited, unless it is short
    enough to guess; only bad ones are counted, and *wait* is their delay.
    """
    header = request.headers.get("Authorization") or ""
    if not header.lower().startswith("bearer "):
        return False, 0
    key = "ip:" + client_ip()
    if auth.check_token(header[7:], strong_only=auth.limiter.limited(key)):
        return True, 0
    return False, auth.limiter.attempt(key)


def password_gate():
    """A 403 response unless this request may do something sensitive: never
    with an API token, and only after the password was typed again recently
    where the account has one (app/auth.py)."""
    if g.get("via_token"):
        return jsonify({"error": "An API token can't do this. Sign in."}), 403
    session = g.get("session")
    if session and auth.confirmation_needed(session):
        return jsonify({"error": "confirm_password"}), 403
    return None


def sign_in(resp, user, method, remember=True):
    """Start a session for *user* on *resp* and note the sign-in."""
    raw = auth.create_session(user["id"], method, remember,
                              request.headers.get("User-Agent", ""), client_ip())
    auth.touch_login(user["id"])
    set_session_cookie(resp, raw, remember)
    auth.log.info("sign-in: %s by %s from %s", user["username"], method, client_ip())
    return resp


def register(app):
    @app.before_request
    def _guard():
        g.session = None
        g.via_token = False
        mode = auth.mode()
        if mode == "none" and request.path != "/api/health":
            # request.host is empty for a name with characters Werkzeug
            # rejects (an underscore), so fall back to what was sent.
            name = _hostname(request.host or request.environ.get("HTTP_HOST", ""))
            if not _host_allowed(name):
                return _wrong_host(name)
        if request.method in _UNSAFE and not _same_site():
            return jsonify({"error": "cross-site request refused"}), 403
        g.session = _session() if mode != "none" or request.path.startswith("/api/auth/") else None
        if mode == "none" or _open_route(request.path) or g.session:
            return None
        ok, wait = _bearer()
        if ok:
            g.via_token = True
            return None
        if wait:
            return (jsonify({"error": f"Too many tries. Wait {wait} seconds.", "retry_after": wait}),
                    429, {"Retry-After": str(wait)})
        if mode == "setup" and request.path.startswith(_SETUP_PREFIX):
            return None
        if request.path.startswith("/api/") or request.path == "/art" or request.method != "GET":
            return jsonify({"error": "authentication required", "mode": mode}), 401
        # A page: the SPA shell, which shows the sign-in page itself.
        return None

    @app.after_request
    def _headers(resp):
        if request.path.startswith(("/api/auth/", "/api/setup/", "/auth/")):
            resp.headers["Cache-Control"] = "no-store"
        # No framing (clickjacking the settings page), no type sniffing, and
        # no full URLs (with their query strings) leaking to other sites.
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        # /art has already set a stricter one of its own.
        if resp.mimetype == "text/html":
            resp.headers.setdefault("Content-Security-Policy", _CSP)
        if request.is_secure:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return resp

