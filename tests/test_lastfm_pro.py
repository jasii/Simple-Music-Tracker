"""Last.fm Pro detection: error 33 stops further data calls for a day."""
from app import lastfm
from app.plugins.metadata.lastfm import LastfmMetadata


class _Resp:
    status_code = 200

    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def test_error_33_stops_further_calls(monkeypatch):
    calls = []

    def fake_get(url, **kw):
        calls.append(kw["params"])
        return _Resp({"error": 33, "message": "Pro required"})

    monkeypatch.setattr(lastfm.ratelimit, "get", fake_get)
    assert lastfm._lastfm_get({"method": "artist.getinfo"}) is None
    assert lastfm.pro_required()
    assert lastfm._lastfm_get({"method": "artist.gettoptags"}) is None
    assert len(calls) == 1


def test_flag_expires_after_a_day(monkeypatch, db):
    lastfm._set_pro_required(True)
    assert lastfm.pro_required()
    real = lastfm.db.get_json_cache
    monkeypatch.setattr(
        lastfm.db, "get_json_cache",
        lambda key, max_age=None: real(key, max_age=-1))
    assert not lastfm.pro_required()


def test_plugin_disabled_while_flag_set():
    plugin = LastfmMetadata()
    assert plugin.enabled()
    lastfm._set_pro_required(True)
    assert not plugin.enabled()


def test_check_api_key_sets_and_clears_flag(monkeypatch, db):
    db.set_setting("lastfm_api_key", "k")
    answers = [{"error": 33, "message": "x"}, {"artist": {"name": "Radiohead"}}]
    monkeypatch.setattr(lastfm.ratelimit, "get",
                        lambda url, **kw: _Resp(answers.pop(0)))
    ok, message = lastfm.check_api_key()
    assert not ok and "Pro" in message and lastfm.pro_required()
    ok, _ = lastfm.check_api_key()
    assert ok and not lastfm.pro_required()


def test_settings_reports_pro_required(client):
    lastfm._set_pro_required(True)
    assert client.get("/api/settings").get_json()["lastfm_pro_required"] is True


def test_saving_api_key_clears_pro_flag(client):
    lastfm._set_pro_required(True)
    client.post("/api/settings", json={"lastfm_api_key": "newkey"})
    assert not lastfm.pro_required()
