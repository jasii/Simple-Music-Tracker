"""Marking several albums owned in one request."""


def test_bulk_owned_marks_and_unmarks_all(client, db, make_artist):
    aid = make_artist("Booka Shade")
    url = f"/api/artists/{aid}/albums/owned/bulk"
    items = [{"title": "Movements", "mbid": "rg-1"}, {"title": "The Sun"}]

    res = client.post(url, json={"items": items, "owned": True})
    assert res.status_code == 200
    assert res.get_json() == {"count": 2, "owned": True}
    assert len(db.owned_index(aid)[0]) == 2

    assert client.post(url, json={"items": items, "owned": False}).status_code == 200
    assert not db.owned_index(aid)[0]


def test_bulk_owned_refuses_bad_lists_whole(client, db, make_artist):
    aid = make_artist("Booka Shade")
    url = f"/api/artists/{aid}/albums/owned/bulk"
    for items in (None, [], "x", [{"title": "A"}, {"title": " "}], [{"title": "A"}] * 1001):
        res = client.post(url, json={"items": items, "owned": True})
        assert res.status_code == 400
        assert res.get_json()["error"]
    assert not db.owned_index(aid)[0]
