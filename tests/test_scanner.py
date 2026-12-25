"""Filesystem scans: removals, quick-scan counts, and the scan queue.

Tags are faked: each "audio file" holds its artist and album as text.
"""

import os
import shutil

import pytest

from app import scanner, scans


@pytest.fixture(autouse=True)
def tags(monkeypatch):
    def extract(path, prefer_album=True):
        try:
            with open(path) as handle:
                name, album = handle.read().split("|")
        except (OSError, ValueError):
            return None, None, None, None, None
        return name, None, album, None, "FLAC"

    monkeypatch.setattr(scanner, "_extract", extract)


@pytest.fixture()
def music(tmp_path):
    root = tmp_path / "music"
    root.mkdir()
    return root


def _add(music, artist, album, tracks=2, folder=None, mtime=None):
    directory = music / (folder or f"{artist}/{album}")
    directory.mkdir(parents=True, exist_ok=True)
    for n in range(tracks):
        path = directory / f"{n}.flac"
        path.write_text(f"{artist}|{album}")
        if mtime:
            os.utime(path, (mtime, mtime))
    return directory


def _scan(music, **kwargs):
    result = scanner.scan_directory(str(music), **kwargs)
    assert "error" not in result, result
    return result


def _albums(db):
    conn = db.get_connection()
    try:
        return {r["title"]: r["track_count"] for r in conn.execute(
            "SELECT title, track_count FROM owned_albums")}
    finally:
        conn.close()


def _counts(db):
    conn = db.get_connection()
    try:
        return {r["name"]: r["track_count"]
                for r in conn.execute("SELECT name, track_count FROM artists")}
    finally:
        conn.close()


def test_deleted_folders_leave_the_library(db, music):
    _add(music, "Clinic", "Fantasy")
    gone = _add(music, "Clinic", "Walking")
    other = _add(music, "DIIV", "Oshin")
    _scan(music)
    conn = db.get_connection()
    db.mark_owned(conn, 1, "Bought on vinyl", source="manual")
    conn.commit()
    conn.close()
    shutil.rmtree(gone)
    shutil.rmtree(other)
    _scan(music)
    assert set(_albums(db)) == {"Fantasy", "Bought on vinyl"}
    assert _counts(db) == {"Clinic": 2, "DIIV": 0}


@pytest.mark.parametrize("quick", [False, True])
def test_unmounted_folder_removes_nothing(db, music, quick):
    _add(music, "Clinic", "Walking")
    _scan(music)
    shutil.rmtree(music)
    assert "error" in scanner.scan_directory(str(music), quick=quick)
    music.mkdir()
    scanner.scan_directory(str(music), quick=quick)
    assert _albums(db) == {"Walking": 2}
    assert _counts(db) == {"Clinic": 2}


def test_unreadable_subfolder_keeps_that_artist(db, music, monkeypatch):
    locked = _add(music, "Clinic", "Walking")
    gone = _add(music, "DIIV", "Oshin")
    _add(music, "Bibio", "Fi")
    _scan(music)
    shutil.rmtree(gone)
    real = os.scandir

    def scandir(path):
        if str(path) == str(locked):
            raise PermissionError(13, "denied", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    _scan(music)
    assert _albums(db) == {"Walking": 2, "Fi": 2}
    assert _counts(db) == {"Clinic": 2, "DIIV": 0, "Bibio": 2}


def test_losing_more_than_half_needs_confirmation(db, music):
    folders = [_add(music, "Clinic", f"Album {n}", tracks=1) for n in range(22)]
    _scan(music)
    for folder in folders[:12]:
        shutil.rmtree(folder)
    result = _scan(music)
    assert result["warning"].startswith("Found far fewer albums than last time")
    assert scanner.get_scan_state()["message"] == result["warning"]
    assert len(_albums(db)) == 22
    assert "warning" not in _scan(music, confirm_removals=True)
    assert len(_albums(db)) == 10


def test_cancelled_scan_removes_nothing(db, music, monkeypatch):
    gone = _add(music, "Clinic", "Walking")
    _add(music, "DIIV", "Oshin")
    _scan(music)
    shutil.rmtree(gone)

    def stop():
        raise scans.Cancelled("cancelled")

    monkeypatch.setattr(scans, "raise_if_stopped", stop)
    with pytest.raises(scans.Cancelled):
        scanner.scan_directory(str(music))
    assert set(_albums(db)) == {"Walking", "Oshin"}
    assert not scanner.get_scan_state()["running"]


def test_quick_scan_replaces_retagged_files(db, music):
    folder = _add(music, "Clinic", "Walking", tracks=3)
    _scan(music)
    assert _scan(music, quick=True)["processed"] == 0
    (folder / "0.flac").write_text("Clinic|Walking With Thee")
    _scan(music, quick=True)
    assert _albums(db) == {"Walking": 2, "Walking With Thee": 1}
    assert _counts(db) == {"Clinic": 3}
    for n in (1, 2):
        (folder / f"{n}.flac").write_text("Clinic|Walking With Thee")
    _scan(music, quick=True)
    assert _albums(db) == {"Walking With Thee": 3}
    assert _counts(db) == {"Clinic": 3}


def test_quick_scan_reads_old_copies_and_moves_once(db, music):
    folder = _add(music, "Clinic", "Walking")
    _scan(music)
    _add(music, "Clinic", "Fantasy", mtime=1_000_000)
    _scan(music, quick=True)
    assert _counts(db) == {"Clinic": 4}
    folder.rename(folder.with_name("Walking (1)"))
    _scan(music, quick=True)
    assert _counts(db) == {"Clinic": 4}
    assert _albums(db) == {"Walking": 2, "Fantasy": 2}


def test_cancelled_quick_scan_does_not_count_twice(db, music, monkeypatch):
    _add(music, "Clinic", "Walking")
    _scan(music)
    _add(music, "Clinic", "Fantasy", tracks=4)
    monkeypatch.setattr(scanner, "FLUSH_EVERY_FILES", 2)
    calls = []

    def stop_late():
        calls.append(1)
        if len(calls) == 5:
            raise scans.Cancelled("cancelled")

    monkeypatch.setattr(scans, "raise_if_stopped", stop_late)
    with pytest.raises(scans.Cancelled):
        scanner.scan_directory(str(music), quick=True)
    monkeypatch.setattr(scans, "raise_if_stopped", lambda: None)
    _scan(music, quick=True)
    assert _counts(db) == {"Clinic": 6}
    assert _albums(db) == {"Walking": 2, "Fantasy": 4}


def test_quick_scan_without_a_file_record_is_full(db, music):
    _add(music, "Clinic", "Walking")
    assert _scan(music, quick=True)["mode"] == "full"
    assert _scan(music, quick=True)["mode"] == "quick"


def test_artist_rescan_is_not_counted_again(db, music):
    db.set_setting("music_directory", str(music))
    _add(music, "Clinic", "Walking")
    _scan(music)
    _add(music, "Clinic", "Fantasy")
    scanner.scan_artist(1)
    assert _scan(music, quick=True)["processed"] == 0
    assert _counts(db) == {"Clinic": 4}


def test_each_artist_is_flushed_about_once(db, music, monkeypatch):
    for n in range(30):
        _add(music, f"Artist {n:02}", "One", tracks=100)
    writes = []
    real = scanner._artist_id
    monkeypatch.setattr(scanner, "_artist_id",
                        lambda conn, name, mbid: writes.append(name) or real(conn, name, mbid))
    assert _scan(music)["files_seen"] == 3000
    assert 30 <= len(writes) <= 40
    assert set(_counts(db).values()) == {100}


@pytest.fixture()
def queue(monkeypatch):
    calls = []
    monkeypatch.setattr(scans, "_runners", {})
    monkeypatch.setattr(scans, "_queue", [])
    monkeypatch.setattr(scans, "_results", {})
    monkeypatch.setattr(scans, "_current", None)
    monkeypatch.setattr(scans, "_ensure_worker", lambda: None)
    scans.register_runner("fake", "Fake", lambda quick, **kw: calls.append((quick, kw)))
    return calls


def test_full_scan_replaces_a_queued_quick_one(db, queue):
    scans.enqueue("fake", quick=True)
    assert scans.enqueue("fake")["state"] == "queued"
    assert scans.enqueue("fake", quick=True)["state"] == "duplicate"
    while scans._run_next():
        pass
    assert queue == [(False, {})]


def test_confirmation_reaches_the_scan(db, queue):
    scans.enqueue("fake", quick=True, confirm_removals=True)
    scans._run_next()
    assert queue == [(False, {"confirm_removals": True})]


def test_warning_is_recorded(db, queue):
    scans.register_runner("fake", "Fake", lambda quick: {"warning": "careful"})
    scans.enqueue("fake")
    scans._run_next()
    assert scans.status()["results"]["fake"]["status"] == "warning"
