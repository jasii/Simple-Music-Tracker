"""Step 1 of the audit: secrets, the image proxy, access token, cross-site."""
import socket

import pytest

from app import netguard


# --- settings secrecy --------------------------------------------------------

def test_settings_get_never_returns_secrets(client, db):
    db.set_setting("plex_token", "s3cret-plex")
    db.set_setting("webhook_headers", "Authorization: Bearer abc")
    data = client.get("/api/settings").get_json()
    body = str(data)
    assert "s3cret-plex" not in body and "Bearer abc" not in body
    assert data["plex_token"] == "" and data["plex_token__set"] is True


def test_blank_secret_keeps_value_and_clear_empties(client, db):
    db.set_setting("webhook_headers", "X-Key: 1")
    client.post("/api/settings", json={"webhook_headers": ""})
    db.invalidate_settings_cache()
    assert db.get_setting("webhook_headers") == "X-Key: 1"
    client.post("/api/settings", json={"webhook_headers": "__clear__"})
    db.invalidate_settings_cache()
    assert (db.get_setting("webhook_headers") or "") == ""


# --- netguard / image proxy -------------------------------------------------

@pytest.mark.parametrize("url", [
    "http://127.0.0.1/x.jpg", "http://10.0.0.5/x.jpg", "http://192.168.1.1/x.jpg",
    "http://169.254.169.254/latest", "http://[::1]/x.jpg", "http://[::ffff:10.0.0.1]/x",
    "ftp://example.com/x", "http://localhost:8080/x",
])
def test_netguard_blocks_private(url):
    with pytest.raises(netguard.Blocked):
        netguard.check(url)


def test_netguard_allows_public(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 80))])
    netguard.check("http://example.com/x.jpg")


class _Resp:
    def __init__(self, status, location=None):
        self.status_code = status
        self.headers = {"Location": location} if location else {}
        self.is_redirect = location is not None

    def close(self):
        pass


def test_netguard_redirect_to_private_is_blocked(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: [
        (0, 0, 0, "", ("10.0.0.1" if host == "inside" else "93.184.216.34", 80))])
    sent = []

    def send(url, **kw):
        sent.append(url)
        return _Resp(302, "http://inside/admin")

    with pytest.raises(netguard.Blocked):
        netguard.get("http://example.com/a.jpg", send=send)
    assert sent == ["http://example.com/a.jpg"]


def test_art_private_url_404s_without_fetching(client, monkeypatch):
    import requests

    def boom(*a, **k):
        raise AssertionError("fetched")

    monkeypatch.setattr(requests, "request", boom)
    monkeypatch.setattr(requests, "get", boom)
    for url in ("http://127.0.0.1:8080/api/settings", "http://10.1.2.3/x.jpg"):
        resp = client.get("/art", query_string={"u": url})
        assert resp.status_code == 404


def test_art_never_redirects(client, db):
    db.set_setting("cache_images", "false")
    resp = client.get("/art", query_string={"u": "http://10.1.2.3/x.jpg"})
    assert resp.status_code == 404


# --- cross-site -------------------------------------------------------------

def test_cross_origin_post_refused(client):
    resp = client.post("/api/settings", json={}, headers={"Origin": "http://evil.example"})
    assert resp.status_code == 403


def test_same_origin_and_headerless_post_allowed(client):
    assert client.post("/api/settings", json={}, headers={"Origin": "http://localhost"}).status_code != 403
    assert client.post("/api/settings", json={}).status_code != 403


# --- access token -----------------------------------------------------------

def test_token_required_when_set(client, monkeypatch):
    monkeypatch.setenv("SMT_AUTH_TOKEN", "letmein")
    assert client.get("/api/nav").status_code == 401
    assert client.get("/api/health").status_code == 200
    # Pages are the app's shell, which asks for sign-in itself.
    assert client.get("/artists").status_code in (200, 503)
    assert client.get("/api/nav", headers={"Authorization": "Bearer letmein"}).status_code == 200


def test_token_sign_in(client, monkeypatch):
    monkeypatch.setenv("SMT_AUTH_TOKEN", "letmein")
    assert client.post("/api/auth/login", json={"token": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"token": "letmein"}).status_code == 200
    assert client.get("/api/nav").status_code == 200


def test_open_without_token(client):
    assert client.get("/api/nav").status_code == 200


# --- response headers ---------------------------------------------------------

def _directives(resp):
    parts = (p.strip().split(" ", 1) for p in resp.headers["Content-Security-Policy"].split(";"))
    return {p[0]: p[1] if len(p) > 1 else "" for p in parts if p[0]}


def test_html_has_a_content_security_policy(client):
    resp = client.get("/no/such/api/page")
    csp = _directives(resp)
    assert resp.mimetype == "text/html"
    assert csp["default-src"] == "'self'"
    assert csp["script-src"] == "'self'"
    assert csp["object-src"] == csp["base-uri"] == "'none'"
    assert csp["frame-ancestors"] == "'none'" and resp.headers["X-Frame-Options"] == "DENY"
    assert "https://www.youtube.com" in csp["frame-src"]


def test_art_keeps_its_stricter_policy(client):
    resp = client.get("/art", query_string={"u": "http://127.0.0.1/x.jpg"})
    assert resp.headers["Content-Security-Policy"] == "sandbox; default-src 'none'"


def test_hsts_only_over_https(client):
    assert "Strict-Transport-Security" not in client.get("/api/health").headers
    resp = client.get("/api/health", base_url="https://localhost")
    assert resp.headers["Strict-Transport-Security"] == "max-age=31536000"


# --- host check (no sign-in) ----------------------------------------------------

def _get_as(client, host, path="/api/settings"):
    return client.get(path, headers={"Host": host})


@pytest.mark.parametrize("host", [
    "localhost", "localhost:8080", "127.0.0.1:8080", "192.168.1.20", "[::1]:8080",
    "tower", "smt_app:8080", "tower.local", "music.lan:8080", "nas.home.arpa",
    "smt.internal", "Tower.LOCAL.",
])
def test_local_host_names_are_allowed(client, host):
    assert _get_as(client, host).status_code == 200


@pytest.mark.parametrize("host", [
    "evil.example", "evil.example:8080", "127.0.0.1.evil.example",
    "tower.local.evil.example", "a_b.evil.example",
])
def test_other_host_names_are_refused(client, host):
    for path in ("/api/settings", "/", "/calendar/x.ics"):
        resp = _get_as(client, host, path)
        assert resp.status_code == 421
        assert "SMT_ALLOWED_HOSTS" in resp.get_data(as_text=True)
    assert _get_as(client, host, "/api/health").status_code == 200


def test_refused_host_is_escaped(client):
    body = _get_as(client, "<script>.evil.example").get_data(as_text=True)
    assert "<script>" not in body


@pytest.mark.parametrize("key", ["base_url", "app_base_url"])
def test_configured_address_is_allowed(client, db, key):
    db.set_setting(key, "https://Music.example.com:8443/smt")
    assert _get_as(client, "music.example.com").status_code == 200
    assert _get_as(client, "other.example.com").status_code == 421


def test_allowed_hosts_variable(client, monkeypatch):
    monkeypatch.setenv("SMT_ALLOWED_HOSTS", " music.example.com, b.example.org:8080 ")
    assert _get_as(client, "music.example.com").status_code == 200
    assert _get_as(client, "b.example.org").status_code == 200
    assert _get_as(client, "evil.example").status_code == 421
    monkeypatch.setenv("SMT_ALLOWED_HOSTS", "*")
    assert _get_as(client, "evil.example").status_code == 200


def test_no_host_check_with_sign_in(client, monkeypatch):
    monkeypatch.setenv("SMT_AUTH_MODE", "local")
    assert _get_as(client, "music.example.com", "/api/auth/state").status_code == 200
    assert _get_as(client, "music.example.com", "/api/settings").status_code == 401


# --- cookies and the calendar feed ----------------------------------------------

def test_plain_cookie_is_ignored_over_https(client, monkeypatch):
    from app import auth

    uid = auth.create_user("owner", "correct horse battery")
    raw = auth.create_session(uid, "password", True, "", "")
    monkeypatch.setenv("SMT_AUTH_MODE", "local")
    def status(cookie, base_url="http://localhost"):
        client.delete_cookie(auth.COOKIE)
        client.delete_cookie(auth.SECURE_COOKIE)
        client.set_cookie(cookie, raw, secure=cookie == auth.SECURE_COOKIE)
        return client.get("/api/settings", base_url=base_url).status_code

    assert status(auth.COOKIE) == 200
    assert status(auth.COOKIE, "https://localhost") == 401
    assert status(auth.SECURE_COOKIE, "https://localhost") == 200


def test_calendar_is_cached_privately(client):
    url = client.get("/api/calendar").get_json()["url"]
    resp = client.get(url)
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "private, max-age=1800"


def test_non_ascii_calendar_token_is_a_404(client):
    client.get("/api/calendar")
    assert client.get("/calendar/%C3%A9.ics").status_code == 404
