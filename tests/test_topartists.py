"""Discover's top artists: source choice, the 204 state, caching."""
import pytest

from app import listenbrainz, topartists


@pytest.fixture
def lb(monkeypatch):
    calls = []
    answer = {"value": [{"name": "Boards of Canada", "mbid": "m1", "plays": 42}]}

    def fake(user, period="overall", count=50):
        calls.append((user, period, count))
        return answer["value"]

    monkeypatch.setattr(listenbrainz, "user_top_artists", fake)
    return calls, answer


def test_source_follows_what_is_set_up(db):
    assert topartists.source() == "listenbrainz"
    db.set_setting("lastfm_username", "someone")
    assert topartists.source() == "lastfm"
    db.set_setting("listenbrainz_username", "lbuser")
    assert topartists.source() == "listenbrainz"
    db.set_setting("discover_source", "lastfm")
    assert topartists.source() == "lastfm"


def test_not_configured_without_username(db, lb):
    result = topartists.top_artists("1month")
    assert result["state"] == topartists.NOT_CONFIGURED and result["artists"] == []
    assert not lb[0]


def test_listenbrainz_artists_and_cache(db, lb):
    db.set_setting("listenbrainz_username", "lbuser")
    result = topartists.top_artists("1month", 50)
    assert result["state"] == topartists.OK and result["source"] == "listenbrainz"
    assert result["artists"][0]["name"] == "Boards of Canada"
    assert result["artists"][0]["playcount"] == 42
    topartists.top_artists("1month", 50)
    assert len(lb[0]) == 1  # second read came from the cache
    assert topartists.cached_top_artists("1month", 50)[0]["name"] == "Boards of Canada"


def test_204_is_not_ready_and_not_cached(db, lb):
    db.set_setting("listenbrainz_username", "lbuser")
    lb[1]["value"] = listenbrainz.STATS_NOT_READY
    result = topartists.top_artists("7day")
    assert result["state"] == topartists.NOT_READY and result["artists"] == []
    lb[1]["value"] = [{"name": "X", "mbid": None, "plays": 1}]
    assert topartists.top_artists("7day")["state"] == topartists.OK


def test_no_answer_is_unavailable_and_not_cached(db, lb):
    db.set_setting("listenbrainz_username", "lbuser")
    lb[1]["value"] = None
    assert topartists.top_artists()["state"] == topartists.UNAVAILABLE
    lb[1]["value"] = []
    result = topartists.top_artists()
    assert result["state"] == topartists.OK and result["artists"] == []


def test_route_reports_state(client, db, lb):
    db.set_setting("listenbrainz_username", "lbuser")
    lb[1]["value"] = listenbrainz.STATS_NOT_READY
    data = client.get("/api/discover/top-artists?period=1month").get_json()
    assert data["state"] == "stats_not_ready" and data["configured"] is True
    lb[1]["value"] = [{"name": "Aphex Twin", "mbid": None, "plays": 3}]
    data = client.get("/api/discover/top-artists?period=overall").get_json()
    assert [a["name"] for a in data["artists"]] == ["Aphex Twin"]
    assert data["artists"][0]["owned"] is False


def test_health_check_message(client, db, lb):
    assert client.post("/api/health/listenbrainz-user").get_json()["ok"] is False
    db.set_setting("listenbrainz_username", "lbuser")
    body = client.post("/api/health/listenbrainz-user").get_json()
    assert body["ok"] and "Boards of Canada" in body["message"]
    lb[1]["value"] = listenbrainz.STATS_NOT_READY
    assert "hasn't calculated" in client.post("/api/health/listenbrainz-user").get_json()["message"]
