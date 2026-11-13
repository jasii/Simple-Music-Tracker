"""Does the library have this release? One answer for every page."""


def test_exact_title_match(db, make_artist):
    aid = make_artist("Clinic")
    db.set_owned(aid, "Wild In The Streets", True)
    rows, links = db.owned_index(aid)
    keys, _sources, _formats = db.match_owned(rows, links, None, "Wild In The Streets")
    assert keys


def test_release_group_id_match(db, make_artist):
    aid = make_artist("DIIV")
    db.set_owned(aid, "Zirp", True, rg_mbid="rg-1")
    rows, links = db.owned_index(aid)
    keys, _s, _f = db.match_owned(rows, links, "rg-1", "ZIRP!")
    assert keys


def test_not_owned(db, make_artist):
    aid = make_artist("Booka Shade")
    rows, links = db.owned_index(aid)
    keys, _s, _f = db.match_owned(rows, links, None, "Club Bizzarre")
    assert not keys


def test_joint_credit_album_counts_for_each_act(db, make_artist):
    """Navidrome files a collaboration under the pairing; each act owns it."""
    aesop = make_artist("Aesop Rock")
    blockhead = make_artist("Blockhead")
    joint = make_artist("Aesop Rock × Blockhead", subscription="none")
    db.set_owned(joint, "Trouble Mountain", True, rg_mbid="joint-rg")
    for aid in (aesop, blockhead):
        rows, links = db.owned_index(aid)
        keys, _s, _f = db.match_owned(rows, links, "other-rg", "Trouble Mountain")
        assert keys, aid


def test_explicit_unlink_wins(db, make_artist):
    aid = make_artist("Bibio")
    db.set_owned(aid, "Phantom Brickworks", True)
    key = db.owned_album_key("Phantom Brickworks")
    db.set_album_link(aid, key, "rg-x", 0)
    rows, links = db.owned_index(aid)
    keys, _s, _f = db.match_owned(rows, links, "rg-x", "Phantom Brickworks")
    assert not keys
