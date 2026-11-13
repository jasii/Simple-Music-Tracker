"""Missing: which releases count as gaps."""
from app import gaps

ARTIST = {"id": 1, "name": "Aesop Rock", "monitor_types": "album,ep"}


def _rg(mbid, title, kind="Album"):
    return {"mbid": mbid, "title": title, "primary_type": kind, "release_date": "2020-01-01"}


def _missing(items, owned_keys=None, skipped=None):
    rows = gaps._rows_for(
        ARTIST, items, {1: owned_keys or {}}, {1: {}}, skipped=skipped or set()
    )
    return [row[5] for kind, row in rows if kind == "missing"]


def test_unowned_release_is_missing():
    assert _missing([_rg("rg-1", "Float")]) == ["Float"]


def test_owned_release_is_not_missing():
    assert _missing([_rg("rg-1", "Float")], owned_keys={"float": "FLAC"}) == []


def test_not_interested_is_never_missing():
    assert _missing([_rg("rg-1", "Float")], skipped={"rg-1"}) == []


def test_unmonitored_type_skipped():
    assert _missing([_rg("rg-s", "A Single", kind="Single")]) == []
