"""Merging, adding and unfollowing artists."""

import io
import os
import zipfile

import pytest

from app import artwork, maintenance, musicbrainz, scanner, tracker


def _exec(db, sql, params=()):
    conn = db.get_connection()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _rows(db, sql):
    conn = db.get_connection()
    try:
        return [dict(r) for r in conn.execute(sql)]
    finally:
        conn.close()


def _merge(client, target, *sources, **body):
    res = client.post(f"/api/artists/{target}/merge",
                      json={"source_ids": list(sources), **body})
    assert res.status_code == 200, res.json
    return res.json


def _names(db):
    return sorted(r["name"] for r in _rows(db, "SELECT name FROM artists"))


def test_merge_moves_every_table(client, db, make_artist, make_release):
    a, b = make_artist("A"), make_artist("B", mbid="mb-b")
    _exec(db, "UPDATE artists SET genres = 'rock', image_url = 'http://x/b.jpg', "
              "bio = 'b bio', image_locked = 1 WHERE id = ?", (b,))
    for aid in (a, b):  # the same row on both sides
        make_release(aid, "Same", "2020-01-01", mbid="rel-same")
        _exec(db, "INSERT INTO album_links (artist_id, album_key, rg_mbid) "
                  "VALUES (?, 'same', 'rg')", (aid,))
        _exec(db, "INSERT INTO grab_log VALUES (?, 'same', 'Same', 'sent', '', 1.0)", (aid,))
        _exec(db, "INSERT INTO artwork_dismissals (artist_id) VALUES (?)", (aid,))
        _exec(db, "INSERT INTO artist_folders VALUES (?, '/m/same')", (aid,))
        _exec(db, "INSERT INTO owned_albums (artist_id, album_key, title) "
                  "VALUES (?, 'same', 'Same')", (aid,))
        _exec(db, "INSERT INTO artist_library_stats (artist_id, source, track_count) "
                  "VALUES (?, 'filesystem', 3)", (aid,))
        db.set_json_cache(f"exclusives:{aid}", {"covered": []})
    _exec(db, "INSERT INTO album_links (artist_id, album_key, rg_mbid) "
              "VALUES (?, 'only-b', 'rg2')", (b,))
    _exec(db, "INSERT INTO grab_log VALUES (?, 'only-b', 'B', 'sent', '', 1.0)", (b,))
    _exec(db, "INSERT INTO download_jobs (artist_id, artist, title, client, status, "
              "created_at, updated_at) VALUES (?, 'B', 'x', 'slskd', 'complete', 1, 1)", (b,))

    _merge(client, a, b)

    for table in ("releases", "album_links", "grab_log", "artwork_dismissals",
                  "artist_folders", "owned_albums", "artist_library_stats", "download_jobs"):
        assert {r["artist_id"] for r in _rows(db, f"SELECT artist_id FROM {table}")} == {a}, table
    assert len(_rows(db, "SELECT * FROM album_links")) == 2
    assert len(_rows(db, "SELECT * FROM grab_log")) == 2
    kept = _rows(db, "SELECT * FROM artists")[0]
    assert (kept["genres"], kept["image_url"], kept["bio"], kept["mbid"]) == (
        "rock", "http://x/b.jpg", "b bio", "mb-b")
    assert (kept["image_locked"], kept["track_count"]) == (1, 6)
    assert db.get_json_cache(f"exclusives:{a}") is None
    assert db.get_json_cache(f"exclusives:{b}") is None


def test_merge_fills_only_blanks(client, db, make_artist):
    a, b, c = make_artist("A"), make_artist("B"), make_artist("C")
    _exec(db, "UPDATE artists SET image_url = 'http://x/a.jpg', image_locked = 1 WHERE id = ?", (a,))
    _exec(db, "UPDATE artists SET image_url = 'http://x/b.jpg' WHERE id = ?", (b,))
    _merge(client, a, b)
    _merge(client, c, a)  # aliases follow their artist
    kept = _rows(db, "SELECT * FROM artists")[0]
    assert (kept["image_url"], kept["image_locked"]) == ("http://x/a.jpg", 1)
    assert {(r["sort_name"], r["artist_id"]) for r in
            _rows(db, "SELECT * FROM artist_aliases")} == {("a", c), ("b", c)}


@pytest.fixture()
def music(tmp_path, monkeypatch):
    def extract(path, prefer_album=True):
        with open(path) as handle:
            name, album = handle.read().split("|")
        return name, None, album, None, "FLAC"

    monkeypatch.setattr(scanner, "_extract", extract)
    root = tmp_path / "music"
    for artist, folder in (("A", "A/Rec"), ("B", "B/Rec")):
        os.makedirs(root / folder)
        for n in range(2):
            (root / folder / f"{n}.flac").write_text(f"{artist}|Rec")
    return root


@pytest.mark.parametrize("flush_every", [1000, 1])
def test_rescan_after_merge_creates_no_artist(client, db, music, monkeypatch, flush_every):
    monkeypatch.setattr(scanner, "FLUSH_EVERY_FILES", flush_every)
    db.set_setting("music_directory", str(music))
    scanner.scan_directory(str(music))
    ids = {r["name"]: r["id"] for r in _rows(db, "SELECT * FROM artists")}
    _merge(client, ids["A"], ids["B"])

    def check():
        assert _names(db) == ["A"]
        assert _rows(db, "SELECT track_count FROM artists") == [{"track_count": 4}]
        assert _rows(db, "SELECT track_count FROM owned_albums") == [{"track_count": 4}]

    for quick in (False, True):
        scanner.scan_directory(str(music), quick=quick)
        check()
    (music / "B" / "Rec" / "0.flac").write_text("B|Rec ")  # one changed file
    scanner.scan_directory(str(music), quick=True)
    check()
    scanner.scan_artist(ids["A"])
    check()


def test_remote_sync_after_merge(client, db, make_artist):
    a, b = make_artist("A"), make_artist("B")
    _merge(client, a, b)
    db.replace_library_owned("plex", [
        {"name": n, "track_count": 2, "albums": [{"title": "Rec", "tracks": 2}]}
        for n in ("B", "A")])
    assert _names(db) == ["A"]
    assert _rows(db, "SELECT track_count FROM owned_albums") == [{"track_count": 4}]
    assert _rows(db, "SELECT track_count FROM artist_library_stats") == [{"track_count": 4}]


def test_rename_keeps_the_old_name_as_alias(client, db, make_artist):
    a, b = make_artist("A"), make_artist("B")
    assert _merge(client, a, b, name="B")["name"] == "B"
    db.replace_library_owned("plex", [{"name": "A", "albums": [{"title": "Rec"}]}])
    assert _names(db) == ["B"]


def test_aliases_are_backed_up(client, db, make_artist):
    a, b = make_artist("A"), make_artist("B")
    _merge(client, a, b)
    data = client.get("/api/backup?sections=artists").data
    assert zipfile.is_zipfile(io.BytesIO(data))
    _exec(db, "DELETE FROM artist_aliases")
    res = client.post("/api/import", data={"file": (io.BytesIO(data), "b.zip")},
                      content_type="multipart/form-data")
    assert res.status_code == 200, res.json
    assert _rows(db, "SELECT sort_name, artist_id FROM artist_aliases") == [
        {"sort_name": "b", "artist_id": a}]


@pytest.fixture()
def lookup(monkeypatch):
    monkeypatch.setattr(tracker, "enqueue_artist", lambda *a, **k: None)
    monkeypatch.setattr(musicbrainz, "extract_mbid", lambda link: link)
    monkeypatch.setattr(musicbrainz, "lookup_artist", lambda mbid: {"name": "Real"})


def test_add_unignores_and_says_what_happened(client, db, make_artist, lookup):
    assert client.post("/api/artists/add", json={"link": "mb-new"}).json["status"] == "new"
    assert client.post("/api/artists/add", json={"link": "mb-new"}).json["status"] == "already"
    _exec(db, "UPDATE artists SET ignored = 1, subscription = 'none'")
    res = client.post("/api/artists/add", json={"link": "mb-new"}).json
    assert (res["status"], res["created"]) == ("followed_again", False)
    assert _rows(db, "SELECT ignored FROM artists") == [{"ignored": 0}]


def test_add_prefers_the_mbid_to_the_name(client, db, make_artist, lookup):
    make_artist("Real", mbid="other")
    wanted = make_artist("Renamed", mbid="mb-1")
    assert client.post("/api/artists/add", json={"link": "mb-1"}).json["id"] == wanted


def _art(url, age_days=30):
    path = os.path.join(artwork.art_dir(), artwork._key(url))
    with open(path, "wb") as handle:
        handle.write(b"x")
    then = os.path.getmtime(path) - age_days * 86400
    os.utime(path, (then, then))
    return path


def test_purge_keeps_covers_in_use(client, db, make_artist, make_release, monkeypatch):
    monkeypatch.setattr(maintenance, "request_art_cleanup", maintenance.clean_art)
    gone = make_artist("Gone", subscription="none", track_count=0, mbid="mb-gone")
    owner = make_artist("Owner", subscription="none", mbid="mb-own")
    parked = make_artist("Followed")
    _exec(db, "INSERT INTO owned_albums (artist_id, album_key, rg_mbid) VALUES (?, 'r', 'rg-own')",
          (owner,))
    _exec(db, "UPDATE artists SET image_url = 'http://x/owner.jpg' WHERE id = ?", (owner,))
    make_release(parked, "R", "2020-01-01")
    _exec(db, "UPDATE releases SET image_url = 'http://x/release.jpg'")
    _exec(db, "INSERT INTO wishlist (artist, album, image, added_at) "
              "VALUES ('W', 'w', 'http://x/wanted.jpg', 1)")
    db.set_discover_cache("lastfm", [{"artist": "D", "album": "d", "image": "http://x/disc.jpg"}])
    db.set_json_cache("album:owner|r", {"image": "http://x/album.jpg"})
    db.set_json_cache("album:gone|r", {"image": "http://x/orphan.jpg"})
    db.set_json_cache("simartinfo:s", {"image_url": "http://x/similar.jpg"})
    db.set_json_cache("disco:mb-own", [{"mbid": "rg-disco"}])
    db.set_json_cache("x:1", [{"thumb": "http://x/thumb.jpg", "cover": "http://x/cover.jpg"}])

    urls = [f"http://x/{n}.jpg" for n in
            ("owner", "release", "wanted", "disc", "album", "similar", "thumb", "cover")]
    urls += [musicbrainz.cover_art_url("rg-own"), musicbrainz.cover_art_url("rg-disco")]
    kept = [_art(u) for u in urls]
    orphan = _art("http://x/orphan.jpg")
    fresh = _art("http://x/fresh.jpg", age_days=1)

    maintenance.purge_artist(owner)
    maintenance.purge_artist(gone)

    assert [p for p in kept if not os.path.exists(p)] == []
    assert not os.path.exists(orphan)
    assert os.path.exists(fresh)


def test_art_cleanup_runs_at_most_hourly(monkeypatch):
    started = []
    monkeypatch.setattr(maintenance, "_art_cleaned_at", None)
    monkeypatch.setattr(maintenance.threading, "Thread",
                        lambda **kw: started.append(kw) or type("T", (), {"start": lambda s: None})())
    assert maintenance.request_art_cleanup() is True
    assert maintenance.request_art_cleanup() is False
    assert len(started) == 1
