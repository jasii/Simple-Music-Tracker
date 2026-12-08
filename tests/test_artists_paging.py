"""Step 7: the Artists page's list, paged and filtered on the server."""


def _set(db, aid, **cols):
    conn = db.get_connection()
    try:
        conn.execute(
            f"UPDATE artists SET {', '.join(f'{k} = ?' for k in cols)} WHERE id = ?",
            [*cols.values(), aid],
        )
        conn.commit()
    finally:
        conn.close()


def _page(client, **params):
    return client.get("/api/artists", query_string={"page": 0, **params}).get_json()


def test_pages_and_ids(client, make_artist):
    for name in ("Clinic", "Bibio", "Air", "DIIV", "Moby"):
        make_artist(name)
    data = _page(client, size=2)
    assert data["total"] == 5 and data["count"] == 2
    assert [a["name"] for a in data["artists"]] == ["Air", "Bibio"]
    assert len(data["ids"]) == 5
    last = _page(client, size=2, page=9)
    assert last["page"] == 2 and [a["name"] for a in last["artists"]] == ["Moby"]
    assert _page(client, size="all")["count"] == 5


def test_search_filter_and_accents(client, make_artist, db):
    make_artist("Björk")
    make_artist("Bjorn Again", subscription="none")
    make_artist("Clinic")
    assert [a["name"] for a in _page(client, q="BJ")["artists"]] == ["Björk", "Bjorn Again"]
    assert [a["name"] for a in _page(client, q="bj", subscription="following")["artists"]] == ["Björk"]
    hidden = make_artist("Ignored One")
    _set(db, hidden, ignored=1)
    assert "Ignored One" not in [a["name"] for a in _page(client)["artists"]]


def test_has_missing_and_column_sort(client, make_artist, db):
    a = make_artist("A")  # 3 albums missing
    b = make_artist("B")  # 1 missing
    c = make_artist("C")  # albums not counted yet
    d = make_artist("D", monitor_types="ep")  # albums not monitored
    _set(db, a, disc_albums=5, owned_albums=2)
    _set(db, b, disc_albums=4, owned_albums=3)
    _set(db, d, disc_albums=9, owned_albums=0)
    assert [x["name"] for x in _page(client, has_missing=1)["artists"]] == ["A", "B"]
    desc = [x["name"] for x in _page(client, col="albums", dir="desc")["artists"]]
    asc = [x["name"] for x in _page(client, col="albums", dir="asc")["artists"]]
    assert desc == ["A", "B", "C", "D"]
    assert asc == ["B", "A", "C", "D"]
    assert c  # unknown counts sort last either way


def test_unpaged_list_unchanged_and_fields(client, make_artist):
    make_artist("Clinic")
    data = client.get("/api/artists").get_json()
    assert set(data) == {"total", "count", "artists"}
    slim = client.get("/api/artists?fields=disc_albums,bogus").get_json()["artists"][0]
    assert set(slim) == {"id", "disc_albums"}


def test_bulk_unfollow_reports_previous(client, make_artist):
    a = make_artist("A", subscription="notify")
    b = make_artist("B", subscription="subscribed")
    r = client.post("/api/artists/subscriptions", json={"ids": [a, b], "state": "none"}).get_json()
    assert r["previous"] == {str(a): "notify", str(b): "subscribed"}


def test_artist_bio_with_unclosed_tag_is_returned_as_text(client, make_artist, db):
    """The bio is shown as plain text, so markup is never interpreted; the
    endpoint hands it back untouched (the frontend renders it as text)."""
    aid = make_artist("Odd Bio")
    bio = "Intro <img src=x onerror=alert(1)"
    _set(db, aid, bio=bio)
    assert client.get(f"/api/artists/{aid}").get_json()["bio"] == bio


def test_artist_endpoint_carries_listeners(client, make_artist, monkeypatch):
    from app import metadata
    aid = make_artist("Counted")
    monkeypatch.setattr(metadata, "artist_info",
                        lambda name, artist_id=None, cached_only=False:
                        {"listeners": 1234} if cached_only else {})
    assert client.get(f"/api/artists/{aid}").get_json()["listeners"] == 1234
