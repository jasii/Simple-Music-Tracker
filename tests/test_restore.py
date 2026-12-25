"""Restoring a backup: all or nothing, and nothing lost on the way round."""

import io
import json
import os
import zipfile

import pytest

from app import artwork, dbhealth

ART = "a" * 40
TABLES = ("artists", "releases", "album_links", "owned_albums",
          "artist_library_stats", "artist_folders")


def _dump(db, table):
    conn = db.get_connection()
    try:
        return sorted((dict(r) for r in conn.execute(f"SELECT * FROM {table}")), key=repr)
    finally:
        conn.close()


def _exec(db, sql, params=()):
    conn = db.get_connection()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def library(db, make_artist, make_release):
    aid = make_artist("Bibio", mbid="mb-bibio")
    make_release(aid, "Phantom Brickworks", "2017-11-03", mbid="rg-pb")
    _exec(db, "UPDATE artists SET genres = 'ambient', image_locked = 1, disc_albums = 9, "
              "owned_albums = 1 WHERE id = ?", (aid,))
    _exec(db, "UPDATE releases SET secondary_types = 'remix'")
    db.set_album_link(aid, "phantom brickworks", "rg-pb", 1)
    _exec(db, "INSERT INTO owned_albums (artist_id, album_key, title, source, format) "
              "VALUES (?, 'phantom brickworks', 'Phantom Brickworks', 'filesystem', 'FLAC')", (aid,))
    _exec(db, "INSERT INTO artist_library_stats (artist_id, source, track_count, last_scanned) "
              "VALUES (?, 'filesystem', 9, 100.0)", (aid,))
    _exec(db, "INSERT INTO artist_folders VALUES (?, '/music/Bibio')", (aid,))
    return aid


def _zip(members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, value in members.items():
            z.writestr(name, value if isinstance(value, (str, bytes)) else json.dumps(value))
    return out.getvalue()


def _post(client, data, name="backup.zip", sections=None):
    form = {"file": (io.BytesIO(data), name)}
    if sections:
        form["sections"] = sections
    return client.post("/api/import", data=form, content_type="multipart/form-data")


def _artists_json(*names):
    return {"artists": [{"id": i, "name": n, "sort_name": n.lower()}
                        for i, n in enumerate(names, 1)], "releases": []}


def test_round_trip_keeps_every_table(client, db, library):
    db.set_setting("default_theme", "light")
    before = {t: _dump(db, t) for t in TABLES}
    data = client.get("/api/backup").data
    for table in TABLES:
        _exec(db, f"DELETE FROM {table}")
    db.set_setting("default_theme", "dark")

    res = _post(client, data)

    assert res.status_code == 200, res.json
    assert {t: _dump(db, t) for t in TABLES} == before
    assert db.get_setting("default_theme") == "light"
    assert res.json["warnings"] == []


@pytest.mark.parametrize("info", [
    {}, {"artists": []}, {"artists": None}, {"artists": "Bibio"}, {"artists": [1]},
    {"artists": [{"id": 1}]},
    {"artists": [{"id": 1, "name": "A"}, {"id": 1, "name": "B"}]},
    {"artists": [{"id": "1", "name": "A"}]},
    {"artists": [{"id": 1, "name": "A", "bio": {}}]},
    {"artists": [{"id": 1, "name": "A"}], "releases": [{"artist_id": 7, "title": "x"}]},
    {"artists": [{"id": 1, "name": "A"}], "releases": {}},
    [],
])
def test_bad_artists_change_nothing(client, db, library, info):
    before = {t: _dump(db, t) for t in TABLES}
    res = _post(client, _zip({"settings.json": {"default_theme": "light"}, "artists.json": info}))
    assert res.status_code == 400
    assert res.json["error"]
    assert {t: _dump(db, t) for t in TABLES} == before
    assert db.get_setting("default_theme") != "light"


def test_manifest_promises_artists_that_are_missing(client, db, library):
    res = _post(client, _zip({"manifest.json": {"sections": ["artists", "settings"]},
                              "settings.json": {"default_theme": "light"}}))
    assert res.status_code == 400
    assert db.get_setting("default_theme") != "light"


def test_failure_halfway_rolls_back(client, db, library):
    before = {t: _dump(db, t) for t in TABLES}
    info = _artists_json("One", "Two")
    info["artists"][1]["sort_name"] = "one"  # unique index, hit on the second row
    res = _post(client, _zip({"artists.json": info}))
    assert res.status_code == 400
    assert {t: _dump(db, t) for t in TABLES} == before


def test_bad_lists_leave_artists_alone(client, db, library):
    res = _post(client, _zip({"artists.json": _artists_json("Other"), "lists.json": {"wishlist": 3}}))
    assert res.status_code == 400
    assert [a["name"] for a in _dump(db, "artists")] == ["Bibio"]


def test_old_backup_clears_owned_keeps_links_and_says_so(client, db, library):
    res = _post(client, _zip({"artists.json": _artists_json("Other", "Bibio")}))
    assert res.status_code == 200, res.json
    for table in ("owned_albums", "artist_library_stats", "artist_folders"):
        assert _dump(db, table) == []
    assert [r["artist_id"] for r in _dump(db, "album_links")] == [2]
    assert any("Scan" in w for w in res.json["warnings"])


def test_stale_artist_ids_are_dropped_or_moved(client, db, library):
    _exec(db, "INSERT INTO grab_log VALUES (?, 'x', 'x', 'sent', '', 1.0)", (library,))
    _exec(db, "INSERT INTO artwork_dismissals (artist_id) VALUES (?)", (library,))
    _exec(db, "INSERT INTO download_jobs (artist_id, artist, title, client, status, created_at, "
              "updated_at) VALUES (?, 'Bibio', 'x', 'slskd', 'complete', 1, 1)", (library,))
    db.set_json_cache(f"artistart:{library}", {"options": []})
    res = _post(client, _zip({"artists.json": _artists_json("Other", "Bibio")}))
    assert res.status_code == 200, res.json
    assert _dump(db, "grab_log") == [] and _dump(db, "artwork_dismissals") == []
    assert _dump(db, "download_jobs")[0]["artist_id"] == 2
    assert db.get_json_cache(f"artistart:{library}") is None


def test_internal_and_password_settings_are_ignored(client, db):
    res = _post(client, _zip({"settings.json": {
        "default_theme": "light", "trackers_removed": "9", "library_gaps_built_at": "5",
        "non_artists_parked": "9", "subsonic_password": "hunter2", "auth_mode": "none",
        "calendar_token": "tok", "subsonic_token": "st", "webhook_url": "https://x.test/h",
    }}))
    assert res.status_code == 200, res.json
    stored = db.get_all_settings()
    assert stored["default_theme"] == "light"
    assert (stored["calendar_token"], stored["subsonic_token"]) == ("tok", "st")
    assert stored["webhook_url"] == "https://x.test/h"
    assert stored.get("trackers_removed") != "9"
    assert stored.get("non_artists_parked") != "9"
    assert stored.get("library_gaps_built_at") != "5"
    assert "subsonic_password" not in stored
    assert "trackers_removed" in res.json["skipped_settings"]
    assert any("trackers_removed" in w for w in res.json["warnings"])


def test_export_leaves_internal_flags_out(client, db):
    db.set_setting("library_gaps_built_at", "5")
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/backup?sections=settings").data))
    assert "library_gaps_built_at" not in json.loads(z.read("settings.json"))


@pytest.mark.parametrize("limit,value", [("_MAX_JSON_BYTES", 20), ("_MAX_UNPACKED_BYTES", 20)])
def test_oversized_is_refused(client, db, library, monkeypatch, limit, value):
    from app.routes import backup

    monkeypatch.setattr(backup, limit, value)
    res = _post(client, _zip({"artists.json": _artists_json("Other")}))
    assert res.status_code == 400
    assert [a["name"] for a in _dump(db, "artists")] == ["Bibio"]


def test_artwork_names_are_checked(client, db, tmp_path):
    res = _post(client, _zip({f"artwork/{ART}": b"img", f"artwork/{ART}.miss": b"",
                              "artwork/../../x": b"bad", "artwork/evil.html": b"bad"}))
    assert res.status_code == 200, res.json
    assert res.json["imported"]["artwork"] == 2
    assert sorted(os.listdir(artwork.art_dir())) == [ART, ART + ".miss"]
    assert not (tmp_path / "x").exists() and not (tmp_path.parent / "x").exists()
    assert res.json["warnings"]


def test_corrupt_artwork_changes_nothing(client, db, library):
    data = bytearray(_zip({"artists.json": _artists_json("Other"), f"artwork/{ART}": b"img" * 50}))
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as z:
        info = z.getinfo(f"artwork/{ART}")
    data[info.header_offset + 30 + len(info.filename) + 1] ^= 0xFF
    res = _post(client, bytes(data))
    assert res.status_code == 400
    assert [a["name"] for a in _dump(db, "artists")] == ["Bibio"]
    assert os.listdir(artwork.art_dir()) == []


def test_not_a_zip_or_json(client):
    assert _post(client, b"PK nonsense", "x.zip").status_code == 400


def test_legacy_json_still_imports(client, db, library):
    payload = {"version": 1, "settings": {"default_theme": "light"}, **_artists_json("Other")}
    res = _post(client, json.dumps(payload).encode(), "backup.json")
    assert res.status_code == 200, res.json
    assert [a["name"] for a in _dump(db, "artists")] == ["Other"]
    assert res.json["imported"]["settings"] == 1


def _pre_import():
    folder = dbhealth.backup_dir()
    if not os.path.isdir(folder):
        return []
    return sorted(n for n in os.listdir(folder) if n.startswith("tracker-before-import-"))


def test_copy_taken_first_and_two_kept(client, db, library):
    db.set_setting("db_snapshots_keep", "0")
    for name in ("One", "Two", "Three"):
        assert _post(client, _zip({"artists.json": _artists_json(name)})).status_code == 200
    names = _pre_import()
    assert len(names) == 2
    import sqlite3
    conn = sqlite3.connect(os.path.join(dbhealth.backup_dir(), names[0]))
    assert conn.execute("SELECT name FROM artists").fetchall() == [("One",)]
    conn.close()


def test_no_copy_no_import(client, db, library, monkeypatch):
    def fail():
        raise dbhealth.SnapshotError("disk full")

    monkeypatch.setattr(dbhealth, "snapshot_before_import", fail)
    res = _post(client, _zip({"artists.json": _artists_json("Other")}))
    assert res.status_code == 500
    assert "disk full" in res.json["error"]
    assert [a["name"] for a in _dump(db, "artists")] == ["Bibio"]


def test_every_section_invalidates_gaps(client, db):
    db.set_setting("library_gaps_built_at", "5")
    assert _post(client, _zip({f"artwork/{ART}": b"img"})).status_code == 200
    assert db.get_setting("library_gaps_built_at") == "0"
