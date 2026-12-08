"""cached_only top tracks/tags make no outside call; the facade falls through."""
import pytest

from app import db as dbmod
from app import lastfm, listenbrainz, metadata, ratelimit

MBID = "a74b1b7f-71a5-4011-9441-d0b5e4122711"


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def boom(*a, **kw):
        calls.append(a)
        raise AssertionError("network call made")

    monkeypatch.setattr(ratelimit, "get", boom)
    monkeypatch.setattr(ratelimit, "request", boom)
    monkeypatch.setattr(listenbrainz.ratelimit, "get", boom)
    monkeypatch.setattr(lastfm, "_lastfm_get", boom)
    dbmod.set_setting("lastfm_api_key", "k")
    return calls


def test_top_tracks_cached_only_no_network(no_network):
    assert metadata.top_tracks("Radiohead", cached_only=True) == []
    assert no_network == []


def test_top_tags_cached_only_no_network(no_network):
    assert metadata.top_tags("Radiohead", cached_only=True) == []
    assert no_network == []


def test_lastfm_top_tags_cached_only_reads_store(no_network):
    assert lastfm.top_tags("Radiohead", cached_only=True) == []
    dbmod.set_json_cache("lftags:radiohead", ["rock", "alt"])
    assert lastfm.top_tags("Radiohead", cached_only=True) == ["rock", "alt"]
    assert no_network == []


def test_facade_falls_through_to_lastfm_when_lb_has_nothing(monkeypatch):
    dbmod.set_setting("lastfm_api_key", "k")
    monkeypatch.setattr(listenbrainz, "top_tracks", lambda *a, **kw: None)
    monkeypatch.setattr(listenbrainz, "artist_tags", lambda *a, **kw: None)
    monkeypatch.setattr(metadata, "_stored_mbid", lambda *a, **kw: MBID)
    monkeypatch.setattr(lastfm, "top_tracks",
                        lambda name, **kw: [{"name": "Creep", "playcount": 5}])
    monkeypatch.setattr(lastfm, "top_tags", lambda name, **kw: ["rock"])
    assert metadata.top_tracks("Radiohead")[0]["name"] == "Creep"
    assert metadata.top_tags("Radiohead") == ["rock"]
