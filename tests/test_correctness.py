"""Step 6 of the audit: live/compilation flag, fresh counts, joint credits."""
from datetime import date, timedelta

from app import album as album_detail
from app import musicbrainz, tracker


def _disco(db, artist_mbid, items):
    db.set_json_cache(musicbrainz._disco_key(artist_mbid), items)


# --- 1. live / compilation on Upcoming ---------------------------------------

def test_upcoming_flags_live_and_compilation(client, db, make_artist, make_release):
    aid = make_artist("Band", mbid="a-1")
    soon = (date.today() + timedelta(days=3)).isoformat()
    make_release(aid, "New Record", soon, mbid="rg-new")
    make_release(aid, "Live at Somewhere", soon, mbid="rg-live")
    _disco(db, "a-1", [
        {"mbid": "rg-new", "title": "New Record", "primary_type": "Album", "secondary_types": []},
        {"mbid": "rg-live", "title": "Live at Somewhere", "primary_type": "Album",
         "secondary_types": ["Live"]},
    ])
    assert tracker.backfill_secondary_types() == 2
    rows = client.get("/api/upcoming/releases").get_json()["releases"]
    flags = {r["title"]: r["secondary"] for r in rows}
    assert flags == {"New Record": False, "Live at Somewhere": True}


def test_secondary_stored_on_refresh():
    assert tracker._secondary({"secondary_types": ["Compilation", "Live"]}) == "compilation,live"
    assert tracker._secondary({}) == ""


# --- 2. counts follow not-interested / owned ---------------------------------

def _artist_counts(db, aid):
    conn = db.get_connection()
    try:
        r = conn.execute("SELECT disc_albums, owned_albums FROM artists WHERE id = ?", (aid,)).fetchone()
    finally:
        conn.close()
    return r["disc_albums"], r["owned_albums"]


def test_not_interested_updates_artist_counts(client, db, make_artist, make_release):
    aid = make_artist("Counted", mbid="a-2")
    old = "2020-01-01"
    make_release(aid, "One", old, mbid="rg-1")
    _disco(db, "a-2", [
        {"mbid": "rg-1", "title": "One", "primary_type": "Album", "secondary_types": [], "release_date": old},
        {"mbid": "rg-2", "title": "Two", "primary_type": "Album", "secondary_types": [], "release_date": old},
    ])
    assert album_detail.recount(aid)
    assert _artist_counts(db, aid) == (2, 0)
    client.post("/api/releases/rg-1/not-interested")
    assert _artist_counts(db, aid)[0] == 1
    client.delete("/api/releases/rg-1/not-interested")
    assert _artist_counts(db, aid)[0] == 2


def test_marking_owned_updates_artist_counts(client, db, make_artist):
    aid = make_artist("Owner", mbid="a-3")
    _disco(db, "a-3", [
        {"mbid": "rg-3", "title": "Three", "primary_type": "Album", "secondary_types": [], "release_date": "2021-01-01"},
    ])
    album_detail.recount(aid)
    assert _artist_counts(db, aid) == (1, 0)
    client.post(f"/api/artists/{aid}/albums/owned", json={"title": "Three", "owned": True, "mbid": "rg-3"})
    assert _artist_counts(db, aid) == (1, 1)


def test_recount_without_cached_discography_is_a_no_op(db, make_artist):
    assert album_detail.recount(make_artist("Uncached", mbid="a-none")) is False


# --- 3. joint-credit cache ----------------------------------------------------

def test_joint_credit_cache_invalidated_by_scan(db, make_artist):
    make_artist("Solo")
    assert db._joint_credit_ids("Solo") == []
    db.replace_library_owned("test", [{"name": "Solo & Friend", "albums": [{"title": "Duo"}]}])
    ids = db._joint_credit_ids("Solo")
    assert len(ids) == 1


# --- 4. Hype Machine EP label -------------------------------------------------

def test_hypem_labels_itunes_ep(monkeypatch):
    from app.plugins.discovery import hypem

    class _R:
        def json(self):
            return [{"artist": "Band", "title": "Song", "dateposted": 1700000000}]

    monkeypatch.setattr(hypem, "get", lambda *a, **k: _R())
    monkeypatch.setattr(hypem, "date_song", lambda a, s: (
        {"album": "Short One - EP", "date": date.today().isoformat()}, False))
    items = hypem.scrape()
    assert items[0]["primary_type"] == "EP" and items[0]["album"] == "Short One"
