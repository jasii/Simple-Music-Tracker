"""Album info, cover and track_album without Last.fm; recorded fixtures only."""
import json
from pathlib import Path

import pytest

from app import db as dbmod
from app import lastfm, listenbrainz, metadata, musicbrainz, ratelimit
from app.plugins import metadata as registry

FIX = Path(__file__).parent / "fixtures" / "listenbrainz"
RG = "b1392450-e666-3926-a536-22c65f834433"


def fixture(name):
    return json.loads((FIX / name).read_text())


def plugin():
    return registry.get_plugin("metadata", "listenbrainz")


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def boom(*a, **kw):
        calls.append(a)
        raise AssertionError("network call made")

    monkeypatch.setattr(ratelimit, "get", boom)
    monkeypatch.setattr(ratelimit, "request", boom)
    monkeypatch.setattr(listenbrainz.ratelimit, "get", boom)
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", boom)
    return calls


def test_cached_only_album_info_no_network(no_network):
    assert plugin().album_info("Radiohead", "OK Computer", cached_only=True) is None
    assert plugin().album_info("Radiohead", "OK Computer", RG, cached_only=True) is None
    out = metadata.album_info("Radiohead", "OK Computer", cached_only=True)
    assert out["image_url"] is None and out["tags"] == []
    assert no_network == []


def test_cached_only_reads_stored_answers(no_network):
    dbmod.set_json_cache(musicbrainz._rg_find_key("Radiohead", "OK Computer"),
                         {"value": RG})
    dbmod.set_json_cache(f"lbrg:{RG}", {"value": {
        "name": "OK Computer", "caa_id": 1, "caa_release_mbid": "x",
        "tags": [{"name": "alternative rock", "count": 5}]}})
    out = plugin().album_info("Radiohead", "OK Computer", cached_only=True)
    assert out == {"image_url": musicbrainz.cover_art_url(RG),
                   "tags": ["alternative rock"]}
    assert no_network == []


def test_album_info_by_name_uses_search_then_lb(monkeypatch):
    def fake_mb(url, params=None, **kw):
        assert "release-group" in url
        return fixture("mb_release_group_search.json")
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", fake_mb)
    monkeypatch.setattr(listenbrainz, "release_group_info",
                        lambda rg, limit=10, cached_only=False: {
                            "caa_id": 7, "tags": [{"name": "rock", "count": 1}]})
    out = plugin().album_info("Radiohead", "OK Computer")
    assert out == {"image_url": musicbrainz.cover_art_url(RG), "tags": ["rock"]}
    assert plugin().album_art("Radiohead", "OK Computer") == out["image_url"]


def test_album_info_stored_mbid_skips_search(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_rate_limited_get",
                        lambda *a, **kw: pytest.fail("searched"))
    monkeypatch.setattr(listenbrainz, "release_group_info",
                        lambda rg, limit=10, cached_only=False: {"caa_id": None, "tags": []})
    assert plugin().album_info("Radiohead", "OK Computer", RG) is None


def test_find_release_group_requires_same_title(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_rate_limited_get",
                        lambda *a, **kw: fixture("mb_release_group_search.json"))
    assert musicbrainz.find_release_group("Radiohead", "Kid A") is None
    assert musicbrainz.find_release_group("Radiohead", "OK Computer") == RG


def test_find_release_group_rejects_other_artist(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_rate_limited_get",
                        lambda *a, **kw: fixture("mb_release_group_search.json"))
    assert musicbrainz.find_release_group("Someone Else", "OK Computer") is None
    assert musicbrainz.find_release_group("RADIOHEAD", "OK Computer") == RG
    assert musicbrainz.find_release_group(
        "Other", "OK Computer", "a74b1b7f-71a5-4011-9441-d0b5e4122711") == RG


def _official(title, date, rg, kind="Album", status="Official"):
    return {"title": title, "status": status, "date": date,
            "release-group": {"id": rg, "title": title, "primary-type": kind}}


def test_track_album_official_album_earliest(monkeypatch):
    seen = {}
    data = fixture("mb_recording_search.json")  # top hits: bootlegs only
    data["recordings"][0]["releases"] += [
        _official("OK Computer", "1997-05-21", RG),
        _official("Pablo Honey", "1993-02-22", "pablo"),
        _official("Karma Police", "1997-08-25", "single", kind="Single"),
        _official("Early", "1990-01-01", "early", status="Promotion"),
    ]

    def fake(url, params=None, **kw):
        seen.update(params)
        return data
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", fake)
    out = musicbrainz.track_album("Radiohead", "Karma Police")
    assert seen["limit"] >= 25
    assert out == {"album": "Pablo Honey", "release_group": "pablo",
                   "date": "1993-02-22",
                   "image_url": musicbrainz.cover_art_url("pablo")}


def test_track_album_skips_other_artist_compilation_live(monkeypatch):
    data = fixture("mb_recording_search.json")
    other = json.loads(json.dumps(data["recordings"][0]))
    other["artist-credit"] = [{"name": "Cover Band", "artist": {"id": "x", "name": "Cover Band"}}]
    other["releases"] = [_official("Covers", "1980-01-01", "covers")]
    data["recordings"].insert(0, other)
    good = data["recordings"][1]
    comp = _official("Hits", "1985-01-01", "hits")
    comp["release-group"]["secondary-types"] = ["Compilation"]
    live = _official("Live", "1986-01-01", "live")
    live["release-group"]["secondary-types"] = ["Live"]
    good["releases"] += [comp, live, _official("OK Computer", "1997-05-21", RG)]
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", lambda *a, **kw: data)
    out = musicbrainz.track_album("Radiohead", "Karma Police")
    assert out["release_group"] == RG


def test_track_album_bootlegs_only_is_empty(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_rate_limited_get",
                        lambda *a, **kw: fixture("mb_recording_search.json"))
    assert musicbrainz.track_album("Radiohead", "Karma Police") == {}


def test_track_album_unreachable_not_stored(monkeypatch):
    import requests

    def down(*a, **kw):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", down)
    assert musicbrainz.track_album("A", "B") == {}
    monkeypatch.setattr(musicbrainz, "_rate_limited_get",
                        lambda *a, **kw: {"recordings": []})
    assert musicbrainz.track_album("A", "B") == {}


def test_facade_track_album_prefers_lastfm_then_musicbrainz(monkeypatch):
    monkeypatch.setattr(lastfm, "track_album",
                        lambda a, t: {"album": "LF", "listeners": 9})
    monkeypatch.setattr(musicbrainz, "track_album",
                        lambda a, t: pytest.fail("asked MusicBrainz"))
    assert metadata.track_album("A", "T")["album"] == "LF"
    monkeypatch.setattr(lastfm, "track_album", lambda a, t: {})
    monkeypatch.setattr(musicbrainz, "track_album", lambda a, t: {"album": "MB"})
    assert metadata.track_album("A", "T") == {"album": "MB"}


def test_cached_only_facade_makes_no_call_for_album_art_defaults(no_network):
    assert "listenbrainz" in registry.priority("album_art")
    assert "listenbrainz" in registry.priority("album_tags")
