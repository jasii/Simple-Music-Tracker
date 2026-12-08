"""Deezer top tracks and the ListenBrainz bot-challenge guard; no live network."""
import json
from pathlib import Path

from app import deezer, listenbrainz, metadata, ratelimit
from app.plugins import get_plugins

FIX = Path(__file__).parent / "fixtures" / "deezer"


def fx(name):
    return json.loads((FIX / name).read_text())


def test_deezer_top_tracks_fetches_and_caches(monkeypatch):
    calls = []

    def fake(url, params=None, max_wait=5):
        calls.append(url)
        return fx("artist_search.json") if "search/artist" in url else fx("artist_top.json")

    monkeypatch.setattr(deezer, "_paced_get", fake)
    got = deezer.top_tracks("Radiohead", limit=2)
    assert [t["name"] for t in got] == ["Creep", "No Surprises"]
    assert got[0]["preview"] == "https://cdn/creep.mp3"
    assert got[1]["preview"] is None
    assert calls[1].endswith("/artist/399999/top")
    assert deezer.top_tracks("Radiohead", limit=2) == got
    assert len(calls) == 2


def test_deezer_top_tracks_cached_only_no_network(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("network call made")

    monkeypatch.setattr(deezer, "_paced_get", boom)
    assert deezer.top_tracks("Nobody Cached", cached_only=True) == []


def test_deezer_top_tracks_unanswered_not_stored(monkeypatch):
    monkeypatch.setattr(deezer, "_paced_get", lambda *a, **kw: None)
    assert deezer.top_tracks("Radiohead", limit=3) is None
    monkeypatch.setattr(deezer, "_paced_get", lambda url, params=None, max_wait=5: (
        fx("artist_search.json") if "search/artist" in url else fx("artist_top.json")))
    assert len(deezer.top_tracks("Radiohead", limit=3)) == 2


def test_plugin_shape_and_default_priority(monkeypatch):
    monkeypatch.setattr(deezer, "top_tracks", lambda *a, **kw: [
        {"name": "Creep", "rank": 5, "preview": "p", "url": "u", "album": "A"}])
    plugin = next(p for p in get_plugins("metadata") if p.key == "deezer")
    assert "top_tracks" in plugin.provides
    out = plugin.top_tracks("Radiohead", limit=1)
    assert out == [{"name": "Creep", "url": "u", "playcount": None, "rank": 5,
                    "preview": "p", "album": "A"}]
    assert metadata.priority("top_tracks")[:3] == ["listenbrainz", "deezer", "lastfm"]


class Html:
    status_code = 200
    headers = {"Content-Type": "text/html; charset=utf-8"}

    def json(self):
        raise ValueError("not json")

    def close(self):
        pass


def test_listenbrainz_html_challenge_is_temporary_failure(monkeypatch):
    calls = []
    backed = []
    monkeypatch.setattr(listenbrainz.ratelimit, "get",
                        lambda url, **kw: calls.append(url) or Html())
    monkeypatch.setattr(ratelimit, "back_off", lambda url, seconds=None: backed.append(seconds))
    mbid = "a74b1b7f-71a5-4011-9441-d0b5e4122711"
    assert listenbrainz.top_tracks(mbid, limit=3) is None
    assert backed == [listenbrainz._CHALLENGE_COOLDOWN]
    assert listenbrainz.top_tracks(mbid, limit=3, cached_only=True) is None


def test_deezer_tracks_carry_rank_not_playcount(monkeypatch):
    monkeypatch.setattr(deezer, "top_tracks", lambda *a, **kw: [
        {"name": "Creep", "rank": 900000, "preview": None, "url": None, "album": None}])
    plugin = next(p for p in get_plugins("metadata") if p.key == "deezer")
    out = plugin.top_tracks("Radiohead", limit=1)
    assert out[0]["playcount"] is None
    assert out[0]["rank"] == 900000


def test_hot_tracks_rank_by_list_position_without_playcount(monkeypatch):
    from app import tracks
    monkeypatch.setattr(metadata, "top_tracks", lambda *a, **kw: [
        {"name": "A", "playcount": None, "rank": 1},
        {"name": "B", "playcount": None, "rank": 9000000},
        {"name": "C", "playcount": None, "rank": 5}])
    out = tracks._mark_hot_tracks("X", [{"name": "A"}, {"name": "B"}, {"name": "C"}])
    assert all(t["playcount"] is None for t in out)
    assert [t["hot"] for t in out] == [True, True, False]
    assert out[0]["popularity"] > out[1]["popularity"] > out[2]["popularity"]
