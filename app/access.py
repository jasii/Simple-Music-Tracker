"""Who may use the app: an optional access token, and a cross-site check.

Access token. Off unless one is set, in ``SMT_AUTH_TOKEN`` or the
``auth_token`` setting (the environment wins). Once set, every request needs
either the login cookie (from ``/login``) or an ``Authorization: Bearer
<token>`` header. API calls without one get 401; pages redirect to
``/login``. A few routes stay open: the login page itself, static files the
login page and service worker need, ``/api/health`` (for container health
checks), and the calendar feed, which has its own token in its URL because
calendar apps can't log in.

Cross-site check. A request that changes something (POST, PUT, PATCH,
DELETE) is refused with 403 when its ``Origin`` -- or, without one, its
``Referer`` -- names a different host than the one it was sent to. That
stops another website from making your browser change settings or delete
things here. Requests with neither header (curl, scripts, other servers)
are allowed: browsers always send ``Origin`` on these.
"""

import hashlib
import hmac
import os
from urllib.parse import quote, urlsplit

from flask import jsonify, redirect, request

from . import db

COOKIE = "smt_auth"
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_OPEN_PREFIXES = ("/static/", "/calendar/")
_OPEN_PATHS = {"/login", "/logout", "/api/health", "/manifest.webmanifest", "/sw.js", "/favicon.ico"}


def token():
    """The access token, or "" when the app is open."""
    return (os.environ.get("SMT_AUTH_TOKEN") or db.get_setting("auth_token") or "").strip()


def _cookie_value(tok):
    # Derived from the token, not the token itself: the cookie never holds
    # the secret, and changing the token logs every browser out.
    return hmac.new(tok.encode(), b"smt-session", hashlib.sha256).hexdigest()


def _authed(tok):
    cookie = request.cookies.get(COOKIE) or ""
    if cookie and hmac.compare_digest(cookie, _cookie_value(tok)):
        return True
    header = request.headers.get("Authorization") or ""
    if header.lower().startswith("bearer "):
        return _equal(header[7:].strip(), tok)
    return False


def _equal(a, b):
    return hmac.compare_digest(a.encode(), b.encode())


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
    hosts = {request.host.lower()}
    # Behind a reverse proxy the Host the app sees may be the proxy's; the
    # address the browser used is then in X-Forwarded-Host.
    forwarded = request.headers.get("X-Forwarded-Host")
    if forwarded:
        hosts.add(forwarded.split(",")[0].strip().lower())
    return _host_of(source) in hosts


def _safe_next(value):
    # Only a path on this site: "//evil.example" is another site.
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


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
  <label for="token">Access token</label>
  <input id="token" name="token" type="password" autocomplete="current-password" autofocus required>
  <input type="hidden" name="next" value="%s">
  <button type="submit">Sign in</button>
</form></body></html>"""


def _login_page(error, nxt):
    from markupsafe import escape

    err = '<p class="err">That token isn\'t right.</p>' if error else ""
    return _LOGIN_PAGE % (err, escape(nxt)), 401 if error else 200, {
        "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store",
    }


def register(app):
    @app.before_request
    def _guard():
        if request.method in _UNSAFE and not _same_site():
            return jsonify({"error": "cross-site request refused"}), 403
        tok = token()
        if not tok or _open_route(request.path) or _authed(tok):
            return None
        if request.path.startswith("/api/") or request.path == "/art":
            return jsonify({"error": "authentication required"}), 401
        return redirect("/login?next=" + quote(request.full_path.rstrip("?"), safe="/"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        tok = token()
        nxt = _safe_next(request.values.get("next"))
        if not tok:
            return redirect(nxt)
        if request.method == "GET":
            return _login_page(False, nxt)
        given = (request.form.get("token") or "").strip()
        if not _equal(given, tok):
            return _login_page(True, nxt)
        resp = redirect(nxt)
        resp.set_cookie(
            COOKIE, _cookie_value(tok), max_age=365 * 86400, httponly=True,
            samesite="Lax", secure=request.is_secure,
        )
        return resp

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        resp = redirect("/login")
        resp.delete_cookie(COOKIE)
        return resp
