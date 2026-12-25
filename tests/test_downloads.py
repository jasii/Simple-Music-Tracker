"""Followed downloads and the slskd client: restarts, cancels, ranking."""
import threading
import time

import pytest

from app import db as dbmod
from app import downloads
from app.plugins.downloader import slskd


class Fake:
    """A download client that records what it was asked, and can be held up."""

    key = "slskd"

    def __init__(self):
        self.listed = {}
        self.enqueued = []
        self.cancelled = []
        self.results = []
        self.searching = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.down = False

    def search_release(self, artist, title, formats=None, minimum=None):
        self.searching.set()
        assert self.release.wait(5)
        return self.results

    def search_track(self, artist, track, formats=None):
        return []

    def enqueue(self, username, files):
        self.enqueued.append((username, [f["filename"] for f in files]))
        for f in files:
            self.listed[(username, f["filename"])] = {"id": f["filename"], "state": "pending"}

    def transfers(self):
        if self.down:
            raise RuntimeError("could not reach slskd")
        return dict(self.listed)

    def cancel(self, username, transfer_id, remove=True):
        self.cancelled.append((username, transfer_id))

    def stall_seconds(self):
        return 3600

    def mix_peers(self):
        return True


@pytest.fixture()
def fake(monkeypatch):
    client = Fake()
    monkeypatch.setattr(downloads, "_client", lambda key: client)
    monkeypatch.setattr("app.plugins.notifier.notify", lambda *a, **k: None)
    downloads._busy.clear()
    return client


@pytest.fixture()
def clock(monkeypatch):
    now = [time.time()]
    monkeypatch.setattr(downloads.time, "time", lambda: now[0])
    return now


def _job(status="downloading", state="queued", title="Album"):
    files = [] if status == "searching" else [{
        "username": "peer", "filename": "x\\01 - Song.flac", "size": 1,
        "track": [1, "song"], "state": state, "attempts": 0, "peers": ["peer"],
        "error": None, "percent": 0, "queued_at": time.time(), "transfer_id": "t1"}]
    job = {"artist": "Band", "title": title, "client": "slskd", "kind": "album",
           "files": files, "alternates": [], "status": status}
    downloads._save(job)
    return job["id"]


def _folder(path, tracks, username="peer", speed=0):
    return {"username": username, "uploadSpeed": speed, "hasFreeUploadSlot": True,
            "files": [{"filename": f"{path}\\{n:02d} - Song {n}.flac", "size": 1}
                      for n in range(1, tracks + 1)]}


def _wait_for_worker(job_id):
    for t in threading.enumerate():
        if t.name == f"slskd-tracks-{job_id}":
            t.join(5)
            assert not t.is_alive()


def test_search_from_an_earlier_process_is_failed(fake):
    job_id = _job(status="searching")
    downloads.poll()
    job = downloads.get(job_id)
    assert (job["status"], job["message"]) == ("failed", "Interrupted by a restart")
    assert downloads.holds("Band", "Album") is False


def test_cancel_during_search_stays_cancelled(fake):
    fake.release.clear()
    fake.results = [{"username": "peer", "path": "x", "format": "flac",
                     "files": [{"filename": "x\\01 - Song.flac", "size": 1}]}]
    job_id = downloads.start_tracks(fake, "Band", "Album", ["Song"])["id"]
    assert fake.searching.wait(5)
    downloads.poll()  # a live search is left alone
    assert downloads.get(job_id)["status"] == "searching"
    downloads.cancel(job_id)
    fake.release.set()
    _wait_for_worker(job_id)
    assert downloads.get(job_id)["status"] == "cancelled"
    assert fake.enqueued == []


def test_cancel_while_enqueueing_takes_the_files_back(fake):
    job_id = _job(state="failed")
    enqueue = fake.enqueue

    def enqueue_then_cancel(username, files):
        enqueue(username, files)
        downloads.cancel(job_id)

    fake.enqueue = enqueue_then_cancel
    assert downloads.retry(job_id)["status"] == "cancelled"
    assert ("peer", "x\\01 - Song.flac") in fake.cancelled


def test_empty_transfer_list_fails_after_the_limit(fake, clock):
    job_id = _job()
    downloads.poll()
    clock[0] += downloads.MISSING_AFTER - 1
    downloads.poll()
    assert downloads.get(job_id)["files"][0]["state"] == "queued"
    clock[0] += 2
    downloads.poll()
    assert downloads.get(job_id)["files"][0]["attempts"] == 1  # failed, asked again


def test_unreachable_slskd_is_not_missing(fake, clock):
    job_id = _job()
    downloads.poll()
    fake.down = True
    clock[0] += downloads.MISSING_AFTER * 2
    downloads.poll()
    fake.down = False
    downloads.poll()
    file = downloads.get(job_id)["files"][0]
    assert (file["state"], file["attempts"]) == ("queued", 0)


def test_a_search_does_not_block_other_downloads(fake):
    slow = _job(state="done", title="Slow")
    other = _job(state="failed", title="Other")
    job = downloads.get(slow)
    job["status"] = "partial"
    job["files"].append({**job["files"][0], "filename": "y", "state": "queued"})
    downloads._save(job)  # nothing failed, so retrying searches afresh
    fake.release.clear()
    thread = threading.Thread(target=downloads.retry, args=(slow,), daemon=True)
    thread.start()
    assert fake.searching.wait(5)
    assert downloads.retry(other)["status"] == "downloading"
    with pytest.raises(RuntimeError):
        downloads.retry(slow)
    assert downloads.cancel(slow)["status"] == "cancelled"
    fake.release.set()
    thread.join(5)
    assert not thread.is_alive()
    assert downloads.get(slow)["status"] == "cancelled"


def test_right_folder_beats_a_discography(db):
    dbmod.set_json_cache("album4:band|album", {
        "tracks": [{"name": f"Song {n}"} for n in range(1, 11)]})
    plugin = slskd.SlskdPlugin()
    other = _folder("Music\\Band\\Another Record", 10, "other")
    for n, f in enumerate(other["files"]):
        f["filename"] = f"Music\\Band\\Another Record\\{n:02d} - Tune {n}.flac"
    found = plugin._candidates(
        [_folder("Music\\Band Discography", 200, "hoarder", speed=10**9),
         other,
         _folder("Music\\Band\\Album Live", 30, "live"),
         _folder("Music\\Band\\Album", 10, "right")],
        release=("Band", "Album", plugin._tracklist("Band", "Album")))
    # The discography holds every track so it stays, but last.
    assert [c["username"] for c in found] == ["right", "live", "hoarder"]


def test_title_match_without_a_tracklist(db):
    found = slskd.SlskdPlugin()._candidates(
        [_folder("m\\Band Discography", 200, "hoarder"),
         _folder("m\\Album\\CD1", 10, "discs"),
         _folder("m\\群青", 10, "kanji")],
        release=("Band", "Album", []))
    assert [c["username"] for c in found] == ["discs"]
    found = slskd.SlskdPlugin()._candidates(
        [_folder("m\\群青", 3, "kanji")], release=("Band", "群青", []))
    assert [c["username"] for c in found] == ["kanji"]


class _Response:
    def __init__(self, status, payload=None):
        self.status_code, self.ok = status, status < 400
        self.content = b"x"
        self._payload = payload

    def json(self):
        return self._payload


def test_one_new_login_on_401(db, monkeypatch):
    dbmod.set_setting("downloader_slskd_url", "http://slskd.test")
    plugin = slskd.SlskdPlugin()
    logins, answers = [], [_Response(401), _Response(200, []), _Response(401), _Response(401)]
    monkeypatch.setattr(plugin._session, "post", lambda *a, **k: (
        logins.append(1),
        _Response(200, {"token": "j", "expires": time.time() + 3600}))[1])
    monkeypatch.setattr(plugin._session, "request", lambda *a, **k: answers.pop(0))
    assert plugin.transfers() == {}
    assert len(logins) == 2
    with pytest.raises(RuntimeError):
        plugin.transfers()
    assert not answers


def test_search_is_deleted_even_when_reading_fails(db, monkeypatch):
    plugin = slskd.SlskdPlugin()
    calls = []

    def api(method, path, **kwargs):
        calls.append(method)
        if method == "GET":
            raise RuntimeError("boom")

    monkeypatch.setattr(plugin, "_api", api)
    monkeypatch.setattr(slskd.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError):
        plugin._search("band album")
    assert calls == ["POST", "GET", "DELETE"]


def test_unreadable_transfer_list_is_an_error(db, monkeypatch):
    plugin = slskd.SlskdPlugin()
    monkeypatch.setattr(plugin, "_api", lambda *a, **k: None)
    with pytest.raises(RuntimeError):
        plugin.transfers()
