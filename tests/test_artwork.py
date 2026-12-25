"""Artwork cache: transient failures are never misses, and /art never serves
anything a browser would run."""
import socket
import threading

import pytest
import requests

from app import artcache, artwork, netguard

URL = "http://img.example.com/cover.jpg"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
HTML = b"<!doctype html><script>alert(1)</script>"


class _Resp:
    is_redirect = False

    def __init__(self, status=200, body=PNG, ctype="image/png", chunk=None):
        self.status_code = status
        self.headers = {"Content-Type": ctype}
        self.body = body
        self.chunk = chunk
        self.closed = False

    def iter_content(self, size):
        size = self.chunk or size
        for start in range(0, len(self.body), size):
            yield self.body[start:start + size]

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _public_dns(*a, **k):
    return [(0, 0, 0, "", ("93.184.216.34", 80))]


def _no_dns(*a, **k):
    raise socket.gaierror("temporary failure in name resolution")


@pytest.fixture()
def upstream(monkeypatch):
    """Answer every image request with whatever the test puts in box[0]."""
    box = [_Resp()]
    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)
    monkeypatch.setattr(artwork.ratelimit, "get", lambda url, **kw: box[0])
    return box


def test_dns_failure_is_not_a_miss(upstream, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _no_dns)
    assert artwork.fetch(URL) is None
    assert artwork.fetch_bytes(URL) is None
    assert not artwork.negative_cached(URL)
    monkeypatch.setattr(socket, "getaddrinfo", _public_dns)
    assert artwork.fetch(URL)


def test_unresolvable_is_still_blocked(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _no_dns)
    with pytest.raises(netguard.Unresolvable):
        netguard.check(URL)
    assert issubclass(netguard.Unresolvable, netguard.Blocked)


def test_private_address_is_still_a_miss(upstream):
    url = "http://127.0.0.1/x.jpg"
    upstream[0] = None
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket, "getaddrinfo",
                   lambda *a, **k: [(0, 0, 0, "", ("127.0.0.1", 80))])
        assert artwork.fetch(url) is None
    assert artwork.negative_cached(url)


@pytest.mark.parametrize("status", [401, 403, 408, 425, 429, 500, 503, 304])
def test_refusals_are_not_misses(upstream, status):
    upstream[0] = _Resp(status)
    assert artwork.fetch(URL) is None
    assert not artwork.negative_cached(URL)


@pytest.mark.parametrize("status", [404, 410])
def test_gone_is_a_miss(upstream, status):
    upstream[0] = _Resp(status)
    assert artwork.fetch(URL) is None
    assert artwork.negative_cached(URL)


@pytest.mark.parametrize("body", [SVG, HTML, b""])
def test_non_image_is_a_miss_whatever_it_claims(upstream, body):
    upstream[0] = _Resp(body=body, ctype="image/png")
    assert artwork.fetch(URL) is None
    assert artwork.negative_cached(URL)
    assert artwork.fetch_bytes(URL) is None
    assert not artwork.cached_path(URL)


@pytest.mark.parametrize("head,expected", [
    (b"\xff\xd8\xff\xe0", "image/jpeg"),
    (PNG, "image/png"),
    (b"GIF89a", "image/gif"),
    (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
    (b"\x00\x00\x00\x1cftypavif\x00\x00\x00\x00", "image/avif"),
    (b"\x00\x00\x00\x1cftypmif1\x00\x00\x00\x00mif1avifmiaf", "image/avif"),
    (b"\x00\x00\x01\x00\x01\x00", "image/x-icon"),
    (b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00", None),
    (SVG, None),
    (HTML, None),
    (b"", None),
])
def test_sniff(head, expected):
    assert artwork.sniff(head) == expected


@pytest.mark.parametrize("resp", [
    _Resp(), _Resp(404), _Resp(403), _Resp(500), _Resp(body=HTML),
])
def test_fetch_closes_the_response(upstream, resp):
    upstream[0] = resp
    resp.closed = False
    artwork.fetch(URL + str(id(resp)))
    assert resp.closed
    resp.closed = False
    artwork.fetch_bytes(URL)
    assert resp.closed


def _assert_hardened(resp):
    assert resp.headers["Content-Security-Policy"] == "sandbox; default-src 'none'"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Content-Disposition"] == "inline"
    assert "public" not in resp.headers.get("Cache-Control", "")


@pytest.mark.parametrize("cache", ["true", "false"])
@pytest.mark.parametrize("body,ctype", [
    (SVG, "image/svg+xml"), (HTML, "text/html"), (HTML, "image/png"),
])
def test_art_never_serves_active_content(db, client, upstream, cache, body, ctype):
    db.set_setting("cache_images", cache)
    upstream[0] = _Resp(body=body, ctype=ctype)
    resp = client.get("/art", query_string={"u": URL})
    assert resp.status_code == 404
    assert resp.mimetype not in ("image/svg+xml",)
    _assert_hardened(resp)


@pytest.mark.parametrize("cache", ["true", "false"])
@pytest.mark.parametrize("body", [PNG, PNG + HTML])
def test_art_serves_the_sniffed_type(db, client, upstream, cache, body):
    db.set_setting("cache_images", cache)
    upstream[0] = _Resp(body=body, ctype="text/html", chunk=3)
    resp = client.get("/art", query_string={"u": URL})
    assert resp.status_code == 200
    assert resp.mimetype == "image/png"
    assert resp.headers["Cache-Control"].startswith("private")
    _assert_hardened(resp)


def test_art_refuses_an_old_cached_non_image(client):
    with open(artwork.path_for(URL), "wb") as fh:
        fh.write(SVG)
    resp = client.get("/art", query_string={"u": URL})
    assert resp.status_code == 404
    _assert_hardened(resp)


@pytest.mark.parametrize("status,replaced", [(503, False), (403, False), (404, True)])
def test_repair_only_after_a_confirmed_miss(upstream, monkeypatch, status, replaced):
    upstream[0] = _Resp(status)
    asked = []
    monkeypatch.setattr(artcache, "_backfill",
                        lambda conn, artist, *a, **k: asked.append(artist))
    monkeypatch.setattr(artcache, "_BATCH_PAUSE", 0)
    monkeypatch.setitem(artcache._job._state, "warmed", 0)
    artist = {"id": 1, "name": "A", "image_url": URL}
    artcache._repair_failures(None, artcache._warm([(artist, URL)]), {"left": 0},
                              threading.Event())
    assert asked == ([artist] if replaced else [])
