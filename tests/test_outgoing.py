"""Requests the app makes to URLs that came from a user or from someone's page."""

import socket

import pytest

from app import netguard, ratelimit, savedaudio, trackvideo
from app.plugins import search

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
ID = "dQw4w9WgXcQ"


class Resp:
    """Just enough of a requests (or, without is_redirect, curl_cffi) answer."""

    def __init__(self, url, status=200, body=b"", headers=None):
        self.url, self.status_code, self.content = url, status, body
        self.headers = headers or {}
        self.ok = status < 400
        self.encoding = "utf-8"

    @property
    def text(self):
        return self.content.decode("utf-8", "replace")

    def iter_content(self, size):
        for i in range(0, len(self.content), size):
            yield self.content[i:i + size]

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


@pytest.fixture()
def web(monkeypatch):
    """A pretend internet: web.pages[url] = Resp; web.asked lists requests."""

    class Web:
        pages = {}
        asked = []

    def send(method, url, **kwargs):
        # A client following redirects itself would skip the checks.
        assert kwargs.get("allow_redirects") is False, url
        Web.asked.append(url)
        return Web.pages.get(url) or Resp(url, 404)

    def resolve(host, port, *args, **kwargs):
        if host.startswith("nas"):
            addr = "192.168.1.5"
        else:
            addr = host if host[0].isdigit() else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port))]

    Web.pages, Web.asked = {}, []
    monkeypatch.setattr(netguard.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(ratelimit, "acquire", lambda *a, **k: None)
    monkeypatch.setattr(ratelimit.requests, "request", send)
    if trackvideo.cffi_requests is not None:
        monkeypatch.setattr(trackvideo.cffi_requests, "request", send)
    monkeypatch.setattr(trackvideo.solver, "fetch_html", lambda url: None)
    return Web


def _redirect(url, to="http://127.0.0.1:1/"):
    return Resp(url, 302, headers={"Location": to})


def _track_html():
    return (f'<div data-youtube-id="{ID}"></div>' + " " * 20_001).encode()


@pytest.mark.parametrize("page_url", [
    "http://127.0.0.1:1/",
    "https://localhost/music/x",
    "https://last.fm.evil.com/music/x",
    "http://www.last.fm/music/x",
    "https://user@www.last.fm/music/x",
    "https://www.last.fm:8443/music/x",
    "https://127.0.0.1\\@www.last.fm/music/x",
    "https://www.last.fm/user/x",
    "https://[",
])
def test_foreign_page_url_is_not_requested(web, client, page_url):
    res = client.get("/api/track-source", query_string={
        "artist": "A", "title": "T", "url": page_url})
    assert res.status_code == 200
    trackvideo.for_track("B", "T", page_url)
    assert all(u.startswith("https://www.last.fm/music/") and "/_/T" in u
               for u in web.asked if "last.fm" in u)
    assert page_url not in web.asked
    assert not any("127.0.0.1" in u or "localhost" in u for u in web.asked)


def test_lastfm_page_url_is_used(web):
    url = "https://www.last.fm/music/A/Album/T"
    web.pages[url] = Resp(url, body=_track_html())
    assert trackvideo.for_track("A", "T", url) == ID
    assert web.asked == [url]


def test_track_page_redirect_to_loopback_is_refused(web):
    page = trackvideo.track_page("A", "T")
    web.pages[page] = _redirect(page)
    assert trackvideo.for_track("A", "T") is None
    assert web.asked == [page]


def test_audio_redirect_to_loopback_is_refused(web):
    url = "https://cdn.example.com/a.mp3"
    web.pages[url] = _redirect(url)
    assert savedaudio._download("k", url, artist="A", title="T") is False
    assert web.asked == [url]


def test_audio_follows_a_public_redirect(web):
    url = "https://cdn.example.com/a"
    final = "https://cdn2.example.com/a.mp3"
    web.pages[url] = _redirect(url, final)
    web.pages[final] = Resp(final, body=b"ID3data")
    assert savedaudio._download("k", url, artist="A", title="T") is True


def test_icon_redirect_to_loopback_is_refused(web):
    web.pages["https://site.example.com/"] = _redirect("x")
    web.pages["https://site.example.com/favicon.ico"] = _redirect("x")
    assert search._find_icon("https://site.example.com") is None
    assert not any("127.0.0.1" in u for u in web.asked)


def test_lan_site_is_reached_but_its_page_cannot_point_elsewhere(web):
    origin = "http://nas.lan:9000"
    html = (b'<link rel="icon" href="http://127.0.0.1:1/a.png">'
            b'<link rel="icon" href="http://nas-other/b.png">'
            b'<link rel="icon" href="/c.png">')
    web.pages[origin + "/"] = Resp(origin + "/", body=html, headers={"Content-Type": "text/html"})
    web.pages[origin + "/c.png"] = Resp(origin, body=PNG)
    assert search._find_icon(origin) == origin + "/c.png"
    assert web.asked == [origin + "/", origin + "/c.png"]


@pytest.mark.parametrize("body", [
    b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
    b"<html></html>",
    PNG + b"0" * (512 * 1024),
])
def test_icon_must_be_a_small_image(web, body):
    url = "https://site.example.com/favicon.ico"
    web.pages[url] = Resp(url, body=body, headers={"Content-Type": "image/png"})
    assert search._find_icon("https://site.example.com") is None


def test_backslash_cannot_disguise_the_host(web):
    with pytest.raises(netguard.Blocked):
        netguard.check("http://127.0.0.1:1\\@example.com/")


def test_old_video_miss_is_asked_again(web, db, monkeypatch):
    monkeypatch.setattr(db, "cache_max_age", lambda kind: {"hit": 1000, "miss": 10}[kind])
    db.set_json_cache(trackvideo._key("A", "T"), {"id": None})
    assert trackvideo.for_track("A", "T") is None
    assert web.asked == []
    conn = db.get_connection()
    conn.execute("UPDATE json_cache SET fetched_at = fetched_at - 100")
    conn.commit()
    conn.close()
    page = trackvideo.track_page("A", "T")
    web.pages[page] = Resp(page, body=_track_html())
    assert trackvideo.for_track("A", "T") == ID


@pytest.mark.parametrize("html", [
    'data-youtube-id="abcdéfghij"',
    "youtu.be/abcdefghé",
    "youtube.com/watch?v=١٢٣٤٥٦٧٨",
])
def test_video_ids_are_ascii(html):
    assert trackvideo._first_id(html) is None
    assert trackvideo._first_id(html + f" youtu.be/{ID}") == ID
