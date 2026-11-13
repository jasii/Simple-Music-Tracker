"""Artist discography: owned flags, counts, and "not interested"."""
from app import album


def _rg(mbid, title, kind="Album"):
    return {"mbid": mbid, "title": title, "primary_type": kind, "release_date": "2020-01-01"}


def test_not_interested_leaves_counts(db, make_artist):
    aid = make_artist("Aesop Rock")
    db.set_owned(aid, "Skelethon", True)
    db.set_release_skipped("rg-instr", True)
    items = [_rg("rg-1", "Skelethon"), _rg("rg-instr", "Garbology Instrumentals"), _rg("rg-2", "Float")]
    groups, owned = album.group_discography(aid, items)
    assert len(groups["album"]) == 3  # still listed
    assert album.counted_totals(groups)["album"] == 2
    assert owned["album"] == 1
    skipped = next(i for i in groups["album"] if i["mbid"] == "rg-instr")
    assert skipped["not_interested"] is True


def test_not_interested_owned_release_not_counted(db, make_artist):
    aid = make_artist("Aesop Rock")
    db.set_owned(aid, "Integrated Tech Solutions", True)
    db.set_release_skipped("rg-dup", True)
    groups, owned = album.group_discography(aid, [_rg("rg-dup", "Integrated Tech Solutions")])
    assert owned["album"] == 0
    assert album.counted_totals(groups)["album"] == 0
