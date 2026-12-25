"""Replacing a source's owned data, and when a library is due for a scan."""

import time

import pytest

from app import scanner, scans


def _rec(name, *titles, tracks=10):
    return {"name": name, "track_count": tracks, "albums": [{"title": t} for t in titles]}


def _counts(db):
    conn = db.get_connection()
    try:
        return {r["name"]: r["track_count"]
                for r in conn.execute("SELECT name, track_count FROM artists")}
    finally:
        conn.close()


def test_artist_gone_from_a_source_loses_its_count(db):
    db.replace_library_owned("plex", [_rec("Clinic", "Walking With Thee"),
                                      _rec("DIIV", "Oshin", tracks=12)])
    db.replace_library_owned("subsonic", [_rec("DIIV", "Oshin", tracks=7)])
    db.replace_library_owned("plex", [_rec("Bibio", "Fi", tracks=3)])
    assert _counts(db) == {"Clinic": 0, "DIIV": 7, "Bibio": 3}


@pytest.mark.parametrize("records", [[], [{"name": "Clinic", "track_count": 0, "albums": []}]])
def test_empty_answer_changes_nothing(db, records):
    db.replace_library_owned("plex", [_rec("Clinic", "Walking With Thee")])
    before = db.library_stats("plex")
    with pytest.raises(db.EmptyScan, match="no albums, so nothing was changed"):
        db.replace_library_owned("plex", records)
    assert db.library_stats("plex") == before
    assert _counts(db) == {"Clinic": 10}


def test_empty_answer_can_be_asked_for(db):
    db.replace_library_owned("plex", [_rec("Clinic", "Walking With Thee")])
    db.replace_library_owned("plex", [], allow_empty=True)
    assert db.library_stats("plex")["albums"] == 0
    assert _counts(db) == {"Clinic": 0}


def test_empty_answer_from_a_source_with_nothing_is_fine(db):
    assert db.replace_library_owned("plex", []) == 0


def test_full_filesystem_scan_finding_nothing_is_an_error(db, tmp_path):
    db.replace_library_owned("filesystem", [_rec("Clinic", "Walking With Thee")])
    before = db.library_stats("filesystem")
    result = scanner.scan_directory(str(tmp_path))
    assert "nothing was changed" in result["error"]
    assert db.library_stats("filesystem") == before
    # With no record of files yet, a quick scan is a full one.
    assert "nothing was changed" in scanner.scan_directory(str(tmp_path), quick=True)["error"]


class _Library:
    key = "fake"
    label = "Fake"

    def __init__(self, hours=24):
        self.hours = hours

    def configured(self):
        return True

    def scan_interval_hours(self):
        return self.hours


@pytest.fixture()
def library(monkeypatch):
    """A scheduled library whose scan does whatever ``outcome`` says."""
    from app import plugins

    plugin = _Library()
    plugin.outcome = lambda: {"albums": 0}
    monkeypatch.setattr(plugins, "get_plugins", lambda kind: [plugin])
    monkeypatch.setattr(scans, "_runners", {})
    monkeypatch.setattr(scans, "_queue", [])
    monkeypatch.setattr(scans, "_results", {})
    scans.register_runner("fake", "Fake", lambda quick: plugin.outcome())
    return plugin


def _run():
    scans._queue.append(scans._job("fake", False))
    scans._run_next()


def _later(monkeypatch, seconds):
    now = time.time() + seconds
    monkeypatch.setattr(scans.time, "time", lambda: now)


def _fail():
    raise RuntimeError("server is down")


def test_failing_scan_is_not_due_again_at_once(library, monkeypatch):
    library.outcome = _fail
    assert scans.due_libraries() == ["fake"]
    _run()
    assert scans.due_libraries() == []
    assert scans.due_libraries() == []
    _later(monkeypatch, 3601)
    assert scans.due_libraries() == ["fake"]


def test_scan_returning_an_error_is_retried_after_an_hour(library, monkeypatch):
    library.outcome = lambda: {"error": "no such folder"}
    _run()
    assert scans.due_libraries() == []
    _later(monkeypatch, 3601)
    assert scans.due_libraries() == ["fake"]


def test_short_interval_also_limits_the_retry(library, monkeypatch):
    library.hours = 0.25
    library.outcome = _fail
    _run()
    _later(monkeypatch, 901)
    assert scans.due_libraries() == ["fake"]


@pytest.mark.parametrize("cancelled", [False, True])
def test_finished_scan_waits_the_whole_interval(library, monkeypatch, cancelled):
    # Nothing is written, so only the recorded attempt can hold it back.
    if cancelled:
        def stop():
            raise scans.Cancelled("cancelled")
        library.outcome = stop
    _run()
    _later(monkeypatch, 3601)
    assert scans.due_libraries() == []
    _later(monkeypatch, 24 * 3600 + 1)
    assert scans.due_libraries() == ["fake"]
