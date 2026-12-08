"""ListenBrainz client against recorded fixtures; no live network."""
import json
from pathlib import Path

import pytest

from app import listenbrainz, ratelimit

FIX = Path(__file__).parent / "fixtures" / "listenbrainz"
MBID = "a74b1b7f-71a5-4011-9441-d0b5e4122711"
RG = "b1392450-e666-3926-a536-22c65f834433"


def fixture(name):
    return json.loads((FIX / name).read_text())


class Resp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code = status
        self._data = data
        self.headers = headers or {}

    def json(self):
        if self._data is None:
            raise ValueError("empty body")
        return self._data

    def close(self):
        pass


@pytest.fixture
def served(monkeypatch):
    """Queue responses; returns (queue, calls). An exception in the queue is raised."""
    queue, calls = [], []

    def fake_get(url, **kw):
        calls.append((url, kw))
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(listenbrainz.ratelimit, "get", fake_get)
    monkeypatch.setattr(listenbrainz.time, "sleep", lambda s: None)
    return queue, calls


def test_top_tracks_sliced_and_cached(served):
    queue, calls = served
    queue.append(Resp(200, fixture("lb_top_recordings_for_artist.json")))
    tracks = listenbrainz.top_tracks(MBID, limit=3)
    assert len(tracks) == 3
    assert tracks[0]["plays"] >= tracks[1]["plays"] >= tracks[2]["plays"]
    assert tracks[0]["name"]
    assert "popularity/top-recordings-for-artist/" + MBID in calls[0][0]
    assert "SimpleMusicTracker" in calls[0][1]["headers"]["User-Agent"]
    assert listenbrainz.top_tracks(MBID, limit=3) == tracks
    assert len(calls) == 1


def test_top_tracks_cached_only_never_calls(served):
    queue, calls = served
    queue.append(Resp(200, fixture("lb_top_recordings_for_artist.json")))
    assert listenbrainz.top_tracks(MBID, 3, cached_only=True) is None
    assert calls == []
    listenbrainz.top_tracks(MBID, 3)
    assert listenbrainz.top_tracks(MBID, 3, cached_only=True)


def test_artist_tags(served):
    served[0].append(Resp(200, fixture("lb_metadata_artist.json")))
    tags = listenbrainz.artist_tags(MBID)
    assert tags and set(tags[0]) == {"name", "count"}
    assert [t["count"] for t in tags] == sorted((t["count"] for t in tags), reverse=True)


def test_release_group_info(served):
    served[0].append(Resp(200, fixture("lb_metadata_release_group.json")))
    info = listenbrainz.release_group_info(RG)
    assert info["name"] == "OK Computer"
    assert info["tags"]


def test_release_group_unknown_is_empty_dict(served):
    served[0].append(Resp(200, {}))
    assert listenbrainz.release_group_info(RG) == {}


def test_artist_listeners(served):
    served[0].append(Resp(200, fixture("lb_artist_listeners.json")))
    got = listenbrainz.artist_listeners(MBID)
    assert got["listeners"] > 0 and got["plays"] >= got["listeners"]


def test_similar_artists_sends_algorithm_to_labs(served):
    queue, calls = served
    queue.append(Resp(200, fixture("lb_similar_artists_v1.json")))
    found = listenbrainz.similar_artists(MBID, limit=5)
    assert 0 < len(found) <= 5
    assert found[0]["name"] and found[0]["mbid"]
    url, kw = calls[0]
    assert url.startswith("https://labs.api.listenbrainz.org/")
    assert kw["params"]["algorithm"] == listenbrainz.SIMILAR_ALGORITHM


def test_similar_artists_unknown_is_empty_list_and_cached(served):
    queue, calls = served
    queue.append(Resp(200, fixture("lb_similar_artists_unknown.json")))
    assert listenbrainz.similar_artists(MBID) == []
    assert listenbrainz.similar_artists(MBID) == []
    assert len(calls) == 1


def test_user_top_artists(served):
    served[0].append(Resp(200, fixture("lb_user_top_artists.json")))
    artists = listenbrainz.user_top_artists("example_user", "overall", 5)
    assert artists and artists[0]["name"] and "plays" in artists[0]
    assert served[1][0][1]["params"]["range"] == "all_time"


def test_user_top_artists_204_is_not_ready(served):
    served[0].append(Resp(204))
    assert listenbrainz.user_top_artists("u", "1month") == listenbrainz.STATS_NOT_READY
    assert served[1][0][1]["params"]["range"] == "month"


def test_204_not_cached_for_other_calls(served):
    queue, calls = served
    queue.append(Resp(204))
    assert listenbrainz.artist_listeners(MBID) is None
    assert listenbrainz.artist_listeners(MBID) is None
    assert len(calls) == 2


def test_throttled_returns_none_and_is_not_cached(served):
    queue, calls = served
    queue.append(ratelimit.Throttled("api.listenbrainz.org", 60))
    assert listenbrainz.similar_artists(MBID) is None
    assert listenbrainz.similar_artists(MBID) is None
    assert len(calls) == 2


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_5xx_retried_then_succeeds(served, status):
    queue, calls = served
    queue.extend([Resp(status), Resp(200, fixture("lb_artist_listeners.json"))])
    assert listenbrainz.artist_listeners(MBID)["listeners"] > 0
    assert len(calls) == 2


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_5xx_forever_gives_none(served, status):
    queue, calls = served
    queue.append(Resp(status))
    assert listenbrainz.artist_listeners(MBID) is None
    assert len(calls) == listenbrainz._MAX_RETRIES + 1


def test_retry_after_honoured_and_capped(served, monkeypatch):
    queue, calls = served
    sleeps = []
    monkeypatch.setattr(listenbrainz.time, "sleep", sleeps.append)
    queue.extend([Resp(503, headers={"Retry-After": "4"}),
                  Resp(503, headers={"Retry-After": "999"}),
                  Resp(200, fixture("lb_artist_listeners.json"))])
    assert listenbrainz.artist_listeners(MBID)["listeners"] > 0
    assert sleeps == [4.0, 10]


def test_400_gives_none(served):
    served[0].append(Resp(400, {"error": "algorithm field required"}))
    assert listenbrainz.similar_artists(MBID) is None


def test_missing_ids_make_no_call(served):
    queue, calls = served
    queue.append(Resp(200, {}))
    assert listenbrainz.top_tracks("") is None
    assert listenbrainz.user_top_artists("") is None
    assert calls == []


def test_429_goes_through_ratelimit_and_backs_off(monkeypatch):
    """The real ratelimit layer: a 429 pauses the shared bucket, then the retry works."""
    ratelimit._buckets.clear()
    answers = [Resp(429, None, {"X-RateLimit-Reset-In": "0"}),
               Resp(200, fixture("lb_artist_listeners.json"))]
    monkeypatch.setattr(ratelimit.requests, "request",
                        lambda method, url, **kw: answers.pop(0))
    monkeypatch.setattr(ratelimit.time, "sleep", lambda s: None)
    assert listenbrainz.artist_listeners(MBID)["listeners"] > 0
    assert not answers


def test_one_call_a_second_across_both_hosts():
    ratelimit._buckets.clear()
    api = "https://api.listenbrainz.org/1/x"
    labs = "https://labs.api.listenbrainz.org/similar-artists/json"
    assert ratelimit._rule_for("api.listenbrainz.org")[1] == ratelimit.Rule(1, 1, cooldown=5)
    assert ratelimit._rule_for("labs.api.listenbrainz.org")[1] == ratelimit.Rule(1, 1, cooldown=5)
    assert (ratelimit._rule_for("labs.api.listenbrainz.org")[0]
            == ratelimit._rule_for("api.listenbrainz.org")[0])
    ratelimit.acquire(api)
    assert ratelimit.strained(labs)


# --- metadata plugin and facade (step 4) -----------------------------------

def _lb_plugin(monkeypatch, calls):
    from app import metadata
    from app.plugins.metadata import lastfm as lfp
    monkeypatch.setattr(lfp.LastfmMetadata, "configured", lambda self: False)
    return metadata


def test_top_tracks_uses_stored_mbid_and_no_name_search(db, served, monkeypatch):
    queue, calls = served
    queue.append(Resp(200, fixture("lb_top_recordings_for_artist.json")))
    conn = db.get_connection()
    conn.execute("INSERT INTO artists (name, sort_name, mbid) VALUES (?, ?, ?)",
                 ("Some Band", "some band", MBID))
    conn.commit()
    conn.close()
    from app import musicbrainz
    monkeypatch.setattr(musicbrainz, "resolve_mbid",
                        lambda n: pytest.fail("name search despite stored mbid"))
    metadata = _lb_plugin(monkeypatch, calls)
    tracks = metadata.top_tracks("Some Band", limit=3)
    assert len(tracks) == 3
    assert tracks[0]["playcount"] >= tracks[1]["playcount"]
    assert MBID in calls[0][0]
    # a second page asking for five reuses the one stored fifty
    assert len(metadata.top_tracks("Some Band", limit=5)) == 5
    assert len(calls) == 1


def test_top_tracks_resolves_unknown_artist_by_name(db, served, monkeypatch):
    queue, calls = served
    queue.append(Resp(200, fixture("lb_top_recordings_for_artist.json")))
    from app import musicbrainz
    monkeypatch.setattr(musicbrainz, "resolve_mbid", lambda n: MBID)
    metadata = _lb_plugin(monkeypatch, calls)
    assert metadata.top_tracks("Nobody Known", limit=2)


def test_top_tracks_cached_only_makes_no_calls(db, served, monkeypatch):
    queue, calls = served
    from app import musicbrainz
    monkeypatch.setattr(musicbrainz, "resolve_mbid",
                        lambda n: pytest.fail("search in cached_only"))
    metadata = _lb_plugin(monkeypatch, calls)
    assert metadata.top_tracks("Nobody Known", limit=2, cached_only=True) == []
    assert calls == []


def test_top_tags_names_from_listenbrainz(db, served, monkeypatch):
    queue, calls = served
    queue.append(Resp(200, fixture("lb_metadata_artist.json")))
    from app import musicbrainz
    monkeypatch.setattr(musicbrainz, "resolve_mbid", lambda n: MBID)
    metadata = _lb_plugin(monkeypatch, calls)
    tags = metadata.top_tags("Whoever", limit=3)
    assert tags and all(isinstance(t, str) for t in tags)
