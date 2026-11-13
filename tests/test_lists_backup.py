"""Backup "lists" section: export, then merge back in."""


def test_round_trip_merges(db, make_artist):
    aid = make_artist("Bibio")
    db.add_wishlist("Bibio", "Phantom Brickworks", mbid="rg-pb")
    db.set_release_skipped("rg-skip", True)
    db.set_album_link(aid, db.owned_album_key("Phantom Brickworks"), "rg-pb", 1)
    exported = db.export_lists()

    db.remove_wishlist(artist="Bibio", album="Phantom Brickworks")
    db.set_release_skipped("rg-skip", False)
    added = db.import_lists(exported)

    assert added["wishlist"] == 1
    assert added["release_skips"] == 1
    assert added["album_links"] == 0  # still there, so nothing new
    assert [w["album"] for w in db.list_wishlist()] == ["Phantom Brickworks"]
    assert "rg-skip" in db.skipped_release_ids()


def test_album_links_follow_artist_name(db, make_artist):
    first = make_artist("Bibio")
    db.set_album_link(first, "phantom brickworks", "rg-pb", 1)
    exported = db.export_lists()
    assert exported["album_links"][0]["artist"] == "Bibio"


def test_import_twice_adds_nothing(db):
    db.add_wishlist("Bibio", "Phantom Brickworks")
    exported = db.export_lists()
    assert db.import_lists(exported)["wishlist"] == 0
