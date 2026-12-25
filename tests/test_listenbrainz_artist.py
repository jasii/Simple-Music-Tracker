"""Artist bio, listeners and similar artists without Last.fm; fixtures only."""
import json
from pathlib import Path

import pytest

from app import db as dbmod
from app import listenbrainz, musicbrainz, ratelimit, wikipedia
from app.plugins import metadata as registry

FIX = Path(__file__).parent / "fixtures" / "listenbrainz"
MBID = "a74b1b7f-71a5-4011-9441-d0b5e4122711"


def fixture(name):
    return json.loads((FIX / name).read_text())


def plugin():
    return registry.get_plugin("metadata", "listenbrainz")


class Resp:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.headers = data, status, {}

    def json(self):
        return self._data

    def close(self):
        pass


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def boom(*a, **kw):
        calls.append(a)
        raise AssertionError("network call made")

    monkeypatch.setattr(ratelimit, "get", boom)
    monkeypatch.setattr(listenbrainz.ratelimit, "get", boom)
    monkeypatch.setattr(wikipedia.ratelimit, "get", boom)
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", boom)
    return calls


@pytest.fixture
def served(monkeypatch):
    """Serve fixtures by URL; returns the list of URLs requested."""
    urls = []

    def fake_get(url, **kw):
        urls.append(url)
        if "wikidata.org" in url:
            return Resp(fixture("wikidata_entity.json"))
        if "wikipedia.org" in url:
            return Resp(fixture("wikipedia_summary.json"))
        if "/stats/artist/" in url:
            return Resp(fixture("lb_artist_listeners.json"))
        if "similar-artists" in url:
            return Resp(fixture("lb_similar_artists_v1.json"))
        return Resp(fixture("lb_metadata_artist.json"))

    monkeypatch.setattr(ratelimit, "get", fake_get)
    monkeypatch.setattr(musicbrainz, "_rate_limited_get",
                        lambda url, params=None, **kw: fixture("mb_artist.json"))
    return urls


def test_artist_info_cached_only_no_network(no_network):
    assert plugin().artist_info("Radiohead", cached_only=True) is None
    dbmod.set_json_cache("mbsearch2:radiohead", {"value": MBID})
    assert plugin().artist_info("Radiohead", cached_only=True) is None
    assert no_network == []


def test_cached_only_reads_stored(no_network):
    dbmod.set_json_cache("mbsearch2:radiohead", {"value": MBID})
    dbmod.set_json_cache(f"wpbio:{MBID}", {"value": "Radiohead are a band."})
    dbmod.set_json_cache(f"lblisteners:{MBID}",
                         {"value": {"listeners": 7, "plays": 9}})
    info = plugin().artist_info("Radiohead", cached_only=True)
    assert info == {"bio": "Radiohead are a band.", "listeners": 7}
    assert no_network == []


def test_bio_chain_and_cache(served):
    bio = wikipedia.artist_bio(MBID)
    assert bio.startswith("Radiohead are an English rock band")
    assert any("Q44190" in u for u in served)
    assert any("/page/summary/Radiohead" in u for u in served)
    before = len(served)
    assert wikipedia.artist_bio(MBID) == bio
    assert len(served) == before


def test_bio_failure_not_cached(monkeypatch):
    monkeypatch.setattr(musicbrainz, "_rate_limited_get",
                        lambda url, params=None, **kw: fixture("mb_artist.json"))
    monkeypatch.setattr(ratelimit, "get", lambda url, **kw: Resp(None, 503))
    assert wikipedia.artist_bio(MBID) is None
    assert dbmod.get_json_cache(f"wpbio:{MBID}", max_age=None) is None


def test_artist_info_and_similar(served):
    dbmod.set_json_cache("mbsearch2:radiohead", {"value": MBID})
    info = plugin().artist_info("Radiohead")
    assert info["bio"].startswith("Radiohead")
    assert info["listeners"] > 0
    assert info["genres"]
    similar = plugin().similar_artists("Radiohead")
    assert similar and {"name", "score"} <= set(similar[0])


def test_provides_bio_and_similar():
    assert {"artist_bio", "artist_similar"} <= set(plugin().provides)


def test_wikipedia_ratelimit_rules():
    for url in ("https://www.wikidata.org/x", "https://en.wikipedia.org/x"):
        name, rule = ratelimit._rule_for(ratelimit._host(url))
        assert name.endswith(("wikidata.org", "wikipedia.org")) and rule.calls == 5
