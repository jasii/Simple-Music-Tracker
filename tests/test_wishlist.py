"""Wanted: albums come off the list once the library has them."""
from app import wishlist


def test_prune_removes_only_owned(db, make_artist):
    aesop = make_artist("Aesop Rock")
    joint = make_artist("Aesop Rock × Blockhead", subscription="none")
    db.set_owned(joint, "Trouble Mountain", True)
    db.add_wishlist("Aesop Rock", "Trouble Mountain")
    db.add_wishlist("Aesop Rock", "Garbology Instrumentals")
    removed = wishlist.prune_owned()
    assert [r["album"] for r in removed] == ["Trouble Mountain"]
    assert [r["album"] for r in db.list_wishlist()] == ["Garbology Instrumentals"]
    assert aesop  # the lead act exists, which is how the wanted row is matched


def test_prune_ignores_unknown_artist(db):
    db.add_wishlist("Nobody We Track", "Some Album")
    assert wishlist.prune_owned() == []
    assert len(db.list_wishlist()) == 1
