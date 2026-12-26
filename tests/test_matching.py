"""Name matching, MusicBrainz lookups and what a refresh removes."""

import unicodedata

import pytest
import requests

from app import album, musicbrainz, names, scanner, tracker


@pytest.mark.parametrize("left, right", [
    ("Black Market Music", "black market music"),
    ("Sigur Rós", "Sigur Ros"),
    ("Björk", "Bjork"),
    ("CHVRCHΞS", "CHVRCHES"),
    ("Don't Save Us", "Dont Save Us"),
    ("夜に駆ける", "夜に駆ける"),
    ("Привет", "ПРИВЕТ"),
    ("Καλημέρα", "καλημέρα"),
    ("!!!", "!!!"),
    ("+/-", "+/-"),
])
def test_same(left, right):
    assert names.same_name(left, right)
    assert names.normalise(left) == names.normalise(right)


@pytest.mark.parametrize("left, right", [
    ("夜に駆ける", "群青"),
    ("Title 夜", "Title 朝"),
    ("がき", "かき"),
    ("Привет", "Пока"),
    ("мой", "мои"),
    ("Καλημέρα", "Καληνύχτα"),
    ("की", "का"),
    ("!!!", "+/-"),
    ("One", "Someone"),
])
def test_different(left, right):
    assert not names.same_name(left, right)
    assert names.normalise(left) != names.normalise(right)


def test_album_track_key_drops_guests_but_not_the_title():
    assert album._norm("Song (feat. X)") == album._norm("Song")
    assert album._norm("群青") != album._norm("夜に駆ける")
    assert album._norm("Feat of Clay")


def _search(monkeypatch, artists):
    seen = []

    def fake(url, params=None):
        seen.append(params)
        return {"artists": artists}

    monkeypatch.setattr(musicbrainz, "_rate_limited_get", fake)
    return seen


@pytest.mark.parametrize("artists, expected", [
    ([{"id": "a", "name": "Other", "score": 100}, {"id": "b", "name": "Bjork", "score": 80}], "b"),
    ([{"id": "a", "name": "Other", "score": 90,
       "aliases": [{"name": "Björk"}]}], "a"),
    ([{"id": "a", "name": "Other", "score": 100}, {"id": "b", "name": "Else", "score": 70}], "a"),
    ([{"id": "a", "name": "Other", "score": 100}, {"id": "b", "name": "Else", "score": 98}], None),
    ([{"id": "a", "name": "Other", "score": 90}], None),
])
def test_artist_search_scores(monkeypatch, artists, expected):
    _search(monkeypatch, artists)
    assert musicbrainz.resolve_mbid("Björk") == expected


def test_artist_search_escapes_the_name(monkeypatch):
    seen = _search(monkeypatch, [])
    musicbrainz.resolve_mbid('The "Best"')
    assert seen[0]["query"] == 'artist:"The \\"Best\\""'


def _status(code):
    def fail(url, params=None):
        response = requests.Response()
        response.status_code = code
        raise requests.HTTPError(response=response)
    return fail


@pytest.mark.parametrize("lookup, key, miss", [
    (musicbrainz.lookup_artist, "mbartist:x", None),
    (musicbrainz.release_tracks, "mbrgtracks2:x", []),
])
def test_only_a_404_is_a_stored_miss(db, monkeypatch, lookup, key, miss):
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", _status(503))
    with pytest.raises(requests.HTTPError):
        lookup("x")
    assert db.get_json_cache(key) is None
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", _status(404))
    assert lookup("x") == miss
    assert db.get_json_cache(key) is not None


def test_find_track_file(db, tmp_path):
    folder = tmp_path / "Artist"
    folder.mkdir()
    files = ["01 - Someone.mp3", "02 - Artist - Zion (Extended Dub).mp3",
             "03 - Artist - Zion.mp3", "Artist - Album - 04 - Fourth.flac",
             "05-artist-fifth.flac", "7 Years.mp3", "08 群青.mp3"]
    for name in files:
        (folder / name).write_bytes(b"")
    db.set_setting("music_directory", str(tmp_path))
    scanner._dirs_cache.clear()

    def found(title):
        path = scanner.find_track_file("Artist", title)
        return path and path.rsplit("/", 1)[1]

    assert found("One") is None
    assert found("Years") is None
    assert found("夜に駆ける") is None
    assert found("Someone") == files[0]
    assert found("Zion") == files[2]
    assert found("Fourth") == files[3]
    assert found("Fifth") == files[4]
    assert found("7 Years") == files[5]
    assert found("群青") == files[6]


def _item(mbid, title, date):
    return {"mbid": mbid, "title": title, "release_date": date, "primary_type": "Album"}


def _releases(db):
    conn = db.get_connection()
    try:
        return {r["mbid"]: dict(r) for r in conn.execute("SELECT * FROM releases")}
    finally:
        conn.close()


def test_reconcile_after_a_complete_fetch(db, make_artist, make_release):
    artist = make_artist("Artist")
    make_release(artist, "Old Title", "2099-01-01", mbid="moved")
    make_release(artist, "Deleted", "2099-01-01", mbid="deleted")
    make_release(artist, "Undated", None, mbid="undated")
    make_release(artist, "Past", "2001-01-01", mbid="past")
    make_release(artist, "Manual", "2099-01-01")
    make_release(artist, "Saved", "2099-01-01", mbid="saved")
    db.add_wishlist("Artist", "Saved")
    conn = db.get_connection()
    conn.execute("UPDATE releases SET notified = 1")
    conn.commit()
    conn.close()

    tracker._reconcile_releases(artist, [])
    assert len(_releases(db)) == 6

    tracker._reconcile_releases(artist, [_item("moved", "New Title", "2099-02-02")])
    left = _releases(db)
    assert set(left) == {"moved", "past", None, "saved"}
    assert left["moved"]["title"] == "New Title"
    assert left["moved"]["release_date"] == "2099-02-02"
    assert left["moved"]["notified"] == 1


def test_short_page_is_not_a_discography(db, monkeypatch):
    pages = iter([{"release-groups": [{"id": "a"}], "release-group-count": 2},
                  {"release-groups": [], "release-group-count": 2}])
    monkeypatch.setattr(musicbrainz, "_rate_limited_get", lambda *a, **kw: next(pages))
    with pytest.raises(requests.RequestException):
        musicbrainz.fetch_discography("x")
    assert musicbrainz.cached_discography("x") is None


def test_partial_date_stays_recent(db, monkeypatch):
    from datetime import date

    year = str(date.today().year)
    monkeypatch.setattr(musicbrainz, "fetch_discography",
                        lambda mbid, max_age=None: [_item("a", "A", year)])
    assert musicbrainz.find_upcoming("Artist", "x")[1]


def test_merged_name_is_known(db, make_artist):
    artist = make_artist("Kept")
    conn = db.get_connection()
    conn.execute("INSERT INTO artist_aliases (sort_name, artist_id) VALUES ('gone', ?)",
                 (artist,))
    conn.execute("INSERT INTO similar_artists (source_artist, name) VALUES ('X', 'Gone')")
    conn.commit()
    assert db.artists_by_name(conn, ["gone"], "id")["gone"]["id"] == artist
    conn.close()
    # Owned under its new name, so no longer a suggestion.
    assert db.similar_artist_rankings() == []


@pytest.mark.parametrize("one, other", [
    ("かき", "かぎ"), ("ハハ", "パパ"), ("ガール", "カール"), ("Мой", "Мои"),
    ("Її", "Іі"),
    ("ปลา", "ปลี"), ("की", "का"),
])
def test_marks_that_make_another_letter_keep_titles_apart(db, one, other):
    assert db.match_key(one) != db.match_key(other)
    assert db.match_key(one) == db.match_key(unicodedata.normalize("NFD", one))


@pytest.mark.parametrize("one, other", [
    ("Beyoncé", "Beyonce"), ("Всё", "Все"), ("Μάτια", "Ματια"), ("I ❤️ U", "I ❤ U"),
    ("ｶﾞｰﾙ", "ガール"),
])
def test_optional_accents_still_match(db, one, other):
    assert db.match_key(one) == db.match_key(other)
