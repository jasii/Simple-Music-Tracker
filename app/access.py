"""Who may use the app: the sign-in check every request goes through, and a
cross-site check.

Sign-in. What a request needs depends on the sign-in mode (app/auth.py):
nothing in mode ``none``; otherwise a session cookie (from signing in) or an
``Authorization: Bearer <token>`` header with ``SMT_AUTH_TOKEN`` or an API
token from Settings. API calls without one get 401; pages redirect to
``/login``. A few routes stay open: the sign-in routes themselves, static
files the sign-in page and service worker need, ``/api/health`` (for
container health checks), and the calendar feed, which has its own token in
its URL because calendar apps can't sign in.

Cross-site check. A request that changes something (POST, PUT, PATCH,
DELETE) is refused with 403 when its ``Origin`` -- or, without one, its
``Referer`` -- names a different host than the one it was sent to. That
stops another website from making your browser change settings or delete
things here. Requests with neither header (curl, scripts, other servers)
are allowed: browsers always send ``Origin`` on these.

Behind a reverse proxy, the address and host the browser used arrive in
``X-Forwarded-*`` headers, which anyone can send. They are believed only
when ``SMT_TRUSTED_PROXIES`` says how many proxies sit in front (see
``trust_proxies``); otherwise they are ignored.
"""

import os
from urllib.parse import quote, urlsplit

from flask import g, jsonify, redirect, request

from . import auth

_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_OPEN_PREFIXES = ("/static/", "/calendar/", "/auth/oidc/")
_OPEN_PATHS = {
    "/login", "/logout", "/api/health", "/manifest.webmanifest", "/sw.js", "/favicon.ico",
    "/api/auth/state", "/api/auth/login", "/api/auth/logout",
}
# Open only while a new install is being set up (app/setup.py).
_SETUP_PREFIX = "/api/setup/"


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


def safe_next(value):
    # Only a path on this site: "//evil.example" is another site.
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


def client_ip():
    return request.remote_addr or ""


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
    raw = request.cookies.get(auth.SECURE_COOKIE) or request.cookies.get(auth.COOKIE)
    return auth.session_for(raw) if raw else None


def _bearer_ok():
    header = request.headers.get("Authorization") or ""
    if not header.lower().startswith("bearer "):
        return False
    wait = auth.limiter.wait("ip:" + client_ip())
    if wait:
        return False
    if auth.check_token(header[7:]):
        return True
    auth.limiter.fail("ip:" + client_ip())
    return False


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
        if request.method in _UNSAFE and not _same_site():
            return jsonify({"error": "cross-site request refused"}), 403
        mode = auth.mode()
        g.session = _session() if mode != "none" or request.path.startswith("/api/auth/") else None
        if mode == "none" or _open_route(request.path) or g.session:
            return None
        if _bearer_ok():
            g.via_token = True
            return None
        if mode == "setup" and request.path.startswith(_SETUP_PREFIX):
            return None
        if request.path.startswith("/api/") or request.path == "/art":
            return jsonify({"error": "authentication required", "mode": mode}), 401
        return redirect("/login?next=" + quote(request.full_path.rstrip("?"), safe="/"))

    @app.after_request
    def _no_store_auth(resp):
        if request.path.startswith(("/api/auth/", "/api/setup/", "/auth/", "/login")):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    _legacy_login(app)


# --- plain HTML sign-in form (replaced by the SPA's /login page) -------------

_LOGIN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in · Simple Music Tracker</title>
<style>
  :root { color-scheme: light dark; font-family: system-ui, sans-serif; }
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 16px; }
  form { width: 100%%; max-width: 320px; display: grid; gap: 12px; }
  h1 { font-size: 1.25rem; margin: 0 0 4px; }
  input, button { font: inherit; padding: 10px 12px; border-radius: 8px; }
  input { border: 1px solid #8886; background: transparent; color: inherit; }
  button { border: 0; background: #2563eb; color: #fff; cursor: pointer; }
  p.err { color: #dc2626; margin: 0; }
</style></head>
<body><form method="post">
  <h1>Simple Music Tracker</h1>
  %s
  %s
  <input type="hidden" name="next" value="%s">
  <button type="submit">Sign in</button>
</form></body></html>"""

_TOKEN_FIELDS = """<label for="token">Access token</label>
  <input id="token" name="token" type="password" autocomplete="current-password" autofocus required>"""
_PASSWORD_FIELDS = """<label for="username">Username</label>
  <input id="username" name="username" autocomplete="username" autofocus required>
  <label for="password">Password</label>
  <input id="password" name="password" type="password" autocomplete="current-password" required>"""


def _login_page(error, nxt, status=None):
    from markupsafe import escape

    fields = _TOKEN_FIELDS if auth.mode() == "token" else _PASSWORD_FIELDS
    err = f'<p class="err">{escape(error)}</p>' if error else ""
    return _LOGIN_PAGE % (err, fields, escape(nxt)), status or (401 if error else 200), {
        "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store",
    }


def _legacy_login(app):
    @app.route("/login", methods=["GET", "POST"])
    def login():
        from .routes.auth import attempt_login

        nxt = safe_next(request.values.get("next"))
        if auth.mode() in ("none", "setup"):
            return redirect(nxt)
        if request.method == "GET":
            return _login_page(None, nxt)
        result = attempt_login(request.form)
        if isinstance(result, tuple):
            body, status = result
            return _login_page(body.get("error") or "Sign-in failed.", nxt, status)
        return result(redirect(nxt))

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        from .routes.auth import end_session

        return end_session(redirect("/login"))
