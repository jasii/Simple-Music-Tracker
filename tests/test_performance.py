"""Step 4 of the audit: the faster paths give the same answers as before."""
import sys

import pytest

from app import main

# app.discover_feed the module: main re-exports a function of the same name.
discover_feed = sys.modules["app.discover_feed"]


def test_owned_indexes_matches_owned_index(db, make_artist):
    aesop = make_artist("Aesop Rock")
    blockhead = make_artist("Blockhead")
    joint = make_artist("Aesop Rock × Blockhead", subscription="none")
    bibio = make_artist("Bibio")
    db.set_owned(joint, "Trouble Mountain", True, rg_mbid="joint-rg")
    db.set_owned(bibio, "Phantom Brickworks", True)
    db.set_album_link(bibio, db.owned_album_key("Phantom Brickworks"), "rg-x", 0)
    ids = [aesop, blockhead, joint, bibio, 9999]
    batch = db.owned_indexes(ids + [aesop])
    assert set(batch) == set(ids)
    for aid in ids:
        assert batch[aid] == db.owned_index(aid), aid
    assert db.owned_indexes([]) == {}


def test_upcoming_marks_past_owned(db, make_artist, client):
    aid = make_artist("Clinic")
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO releases (artist_id, mbid, title, release_date, primary_type) "
            "VALUES (?, 'rg-old', 'Wheeltappers', '2020-03-01', 'Album'), "
            "(?, 'rg-new', 'Fantasy Island', '2099-01-01', 'Album')",
            (aid, aid),
        )
        conn.commit()
    finally:
        conn.close()
    db.set_owned(aid, "Wheeltappers", True)
    data = client.get("/api/upcoming/releases?from=2019-01-01&to=2100-01-01").get_json()
    by_title = {r["title"]: r for r in data["releases"]}
    assert by_title["Wheeltappers"]["owned"] is True
    assert "owned" not in by_title["Fantasy Island"]


def test_drop_credit_owned(db, make_artist):
    make_artist("Moby")
    make_artist("Gorillaz")
    artists = [
        {"name": "Moby & India Carney"},
        {"name": "Gorillaz feat. A, B, C and D"},
        {"name": "Nobody You Know"},
    ]
    assert [a["name"] for a in main._drop_credit_owned(artists)] == ["Nobody You Know"]


@pytest.fixture()
def no_scrapes(monkeypatch):
    """Reading the feed starts background scrapes that outlive the test."""
    monkeypatch.setattr(discover_feed, "_kick_refresh", lambda key, plugin: None)


def test_discover_feed_304_when_unchanged(client, no_scrapes):
    first = client.get("/api/discover/releases")
    tag = first.headers.get("ETag")
    assert first.status_code == 200 and tag
    again = client.get("/api/discover/releases", headers={"If-None-Match": tag})
    assert again.status_code == 304 and not again.data
    other = client.get("/api/discover/releases", headers={"If-None-Match": '"nope"'})
    assert other.status_code == 200


def test_discover_etag_survives_gzip(client, no_scrapes):
    first = client.get("/api/discover/releases", headers={"Accept-Encoding": "gzip"})
    tag = first.headers.get("ETag")
    again = client.get("/api/discover/releases",
                       headers={"Accept-Encoding": "gzip", "If-None-Match": tag})
    # A tiny empty feed isn't compressed; either way the tag must round-trip.
    assert again.status_code == 304
