"""Missing: which releases count as gaps."""
import threading
import time

import pytest

from app import gaps

ARTIST = {"id": 1, "name": "Aesop Rock", "monitor_types": "album,ep"}


def _rg(mbid, title, kind="Album"):
    return {"mbid": mbid, "title": title, "primary_type": kind, "release_date": "2020-01-01"}


def _missing(items, owned_keys=None, skipped=None):
    rows = gaps._rows_for(
        ARTIST, items, {1: owned_keys or {}}, {1: {}}, skipped=skipped or set()
    )
    return [row[5] for kind, row in rows if kind == "missing"]


def test_unowned_release_is_missing():
    assert _missing([_rg("rg-1", "Float")]) == ["Float"]


def test_owned_release_is_not_missing():
    assert _missing([_rg("rg-1", "Float")], owned_keys={"float": "FLAC"}) == []


def test_not_interested_is_never_missing():
    assert _missing([_rg("rg-1", "Float")], skipped={"rg-1"}) == []


def test_unmonitored_type_skipped():
    assert _missing([_rg("rg-s", "A Single", kind="Single")]) == []


@pytest.fixture()
def library(db, make_artist):
    """One artist with a studio album and a live one, neither owned; table built."""
    aid = make_artist("Aesop Rock", mbid="a-1")
    db.set_json_cache("disco:a-1", [
        _rg("rg-1", "Float"),
        {**_rg("rg-2", "Live"), "secondary_types": ["Live"]},
    ])
    gaps.rebuild()
    return aid


def _settle():
    deadline = time.time() + 5
    while gaps.rebuilding() and time.time() < deadline:
        time.sleep(0.01)
    assert not gaps.rebuilding()


def _titles():
    return [r["title"] for r in gaps.filtered("missing")[0]]


def test_stale_read_returns_old_rows_at_once(library, db, monkeypatch):
    release = threading.Event()
    real = gaps._rows_for

    def slow(*args, **kwargs):
        release.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(gaps, "_rows_for", slow)
    db.set_json_cache("disco:a-1", [_rg("rg-3", "Bazooka Tooth")])
    gaps.invalidate()
    try:
        assert _titles() == ["Float"]
        assert gaps.rebuilding()
    finally:
        release.set()
    _settle()
    assert not gaps.stale()
    assert _titles() == ["Bazooka Tooth"]


def test_never_built_makes_the_caller_wait(db, make_artist):
    make_artist("Aesop Rock", mbid="a-1")
    db.set_json_cache("disco:a-1", [_rg("rg-1", "Float")])
    assert _titles() == ["Float"]


def test_invalidate_during_a_rebuild_triggers_another(library, monkeypatch):
    real = gaps._rows_for
    runs = []

    def change_once(*args, **kwargs):
        runs.append(1)
        if len(runs) == 1:
            gaps.invalidate()
        return real(*args, **kwargs)

    monkeypatch.setattr(gaps, "_rows_for", change_once)
    gaps.rebuild_async(force=True)
    _settle()
    assert len(runs) == 2
    assert not gaps.stale()


def test_other_writes_succeed_during_compute(library, db, monkeypatch):
    real = gaps._rows_for
    done = []

    def write_meanwhile(*args, **kwargs):
        writer = threading.Thread(
            target=lambda: db.set_setting("default_theme", "light"), daemon=True)
        writer.start()
        writer.join(2)
        done.append(not writer.is_alive())
        return real(*args, **kwargs)

    monkeypatch.setattr(gaps, "_rows_for", write_meanwhile)
    gaps.rebuild()
    assert done == [True]
    assert db.get_setting("default_theme") == "light"


def test_total_ignores_filters_and_filtered_applies_them(library, client):
    body = client.get("/api/library/missing").json
    assert (body["total"], body["filtered"], body["missing_total"]) == (2, 1, 2)
    assert body["rebuilding"] is False


@pytest.mark.parametrize("path,body", [
    ("/api/artists/{}/ignore", {"ignored": True}),
    ("/api/artists/{}/monitor-types", {"types": ["ep"]}),
])
def test_artist_changes_invalidate(library, client, monkeypatch, path, body):
    from app import tracker

    monkeypatch.setattr(tracker, "enqueue_artist", lambda artist_id: True)
    assert client.post(path.format(library), json=body).status_code == 200
    assert gaps.stale()
    client.get("/api/library/missing")
    _settle()
    assert client.get("/api/library/missing").json["total"] == 0


def test_unignore_brings_rows_back(library, client):
    client.post("/api/artists/ignore", json={"ids": [library], "ignored": True})
    gaps.rebuild()
    assert _titles() == []
    client.post("/api/artists/ignore", json={"ids": [library], "ignored": False})
    assert gaps.stale()
    gaps.rebuild()
    assert _titles() == ["Float"]
