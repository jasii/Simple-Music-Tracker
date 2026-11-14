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
    assert client.get("/artists").status_code == 302
    assert client.get("/api/nav", headers={"Authorization": "Bearer letmein"}).status_code == 200


def test_login_sets_cookie(client, monkeypatch):
    monkeypatch.setenv("SMT_AUTH_TOKEN", "letmein")
    assert client.post("/login", data={"token": "nope"}).status_code == 401
    resp = client.post("/login", data={"token": "letmein", "next": "//evil.example"})
    assert resp.status_code == 302 and resp.headers["Location"] == "/"
    assert client.get("/api/nav").status_code == 200


def test_open_without_token(client, monkeypatch):
    monkeypatch.delenv("SMT_AUTH_TOKEN", raising=False)
    assert client.get("/api/nav").status_code == 200
