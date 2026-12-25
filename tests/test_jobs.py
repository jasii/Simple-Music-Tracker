"""Stop flags, the video audio cache and the small leaks around background work."""

import threading

import pytest

from app import (artwork, metascan, prewarm, savedaudio, similar,
                 similar_enrich, similar_scan, videoaudio)


def _join(before):
    """Wait for the threads started since *before* was taken."""
    for thread in set(threading.enumerate()) - before:
        thread.join(5)
        assert not thread.is_alive()


def _boom(*args, **kwargs):
    raise RuntimeError("boom")


@pytest.mark.parametrize("module, owner, attr", [
    (prewarm, prewarm, "releases"),
    (prewarm, savedaudio, "reconcile"),
    (similar_scan, similar_scan, "_owned_artist_names"),
    (similar_enrich, None, "similar_artists_missing_genres"),
    (metascan, metascan, "_pending"),
])
def test_error_in_the_first_phase_resets_the_state(db, monkeypatch, module, owner, attr):
    monkeypatch.setattr(prewarm, "releases", lambda: [])
    monkeypatch.setattr(prewarm.topartists, "top_artists", lambda *a: [])
    monkeypatch.setattr(prewarm.critics, "scores", lambda: {})
    monkeypatch.setattr(similar, "sources_available", lambda: True)
    monkeypatch.setattr(similar_enrich, "_configured", lambda: True)
    monkeypatch.setattr(owner or db, attr, _boom)

    before = set(threading.enumerate())
    assert module.start()
    _join(before)

    assert module.get_state()["running"] is False
    assert "boom" in module.get_state()["message"]


@pytest.mark.parametrize("module", [prewarm, similar_scan, similar_enrich, metascan])
def test_stop_right_after_start_stops_the_job(db, make_artist, monkeypatch, module):
    make_artist("Someone")
    worked = []
    go = threading.Event()
    real_thread = threading.Thread

    def held_thread(*args, target=None, **kwargs):
        # The job's thread does nothing until stop() has been pressed.
        def run(*a, **k):
            go.wait(5)
            target(*a, **k)
        return real_thread(*args, target=run, **kwargs)

    monkeypatch.setattr(threading, "Thread", held_thread)
    monkeypatch.setattr(prewarm, "releases", lambda: [("A", "B", None, [])])
    monkeypatch.setattr(prewarm, "warm_release", lambda *a: worked.append(a) or "silent")
    monkeypatch.setattr(prewarm.topartists, "top_artists", lambda *a: [])
    monkeypatch.setattr(prewarm.critics, "scores", lambda: {})
    monkeypatch.setattr(similar, "sources_available", lambda: True)
    monkeypatch.setattr(similar, "collect", lambda n: worked.append(n) or ([], []))
    monkeypatch.setattr(similar, "cached_info", lambda n: None)
    monkeypatch.setattr(similar, "artist_info", lambda n: worked.append(n))
    monkeypatch.setattr(similar_enrich, "_configured", lambda: True)
    monkeypatch.setattr(db, "similar_artists_missing_genres", lambda limit: ["X"])
    monkeypatch.setattr(metascan.metadata, "artist_info",
                        lambda *a, **k: worked.append(a) or {})
    monkeypatch.setattr(metascan.metadata, "usable_artist_image", lambda *a, **k: None)
    monkeypatch.setattr("time.sleep", lambda s: None)

    before = set(threading.enumerate())
    assert module.start()
    module.stop()
    go.set()
    _join(before)

    assert worked == []
    assert module.get_state()["running"] is False


@pytest.mark.parametrize("url_state, replaced", [("temporary", False), ("gone", True)])
def test_fill_replaces_only_a_confirmed_miss(db, make_artist, monkeypatch, url_state, replaced):
    artist = make_artist("Someone")
    conn = db.get_connection()
    conn.execute("UPDATE artists SET image_url = 'http://old' WHERE id = ?", (artist,))
    conn.commit()
    conn.close()
    monkeypatch.setattr(artwork, "fetch", lambda url: None)
    monkeypatch.setattr(artwork, "negative_cached", lambda url: url_state == "gone")
    monkeypatch.setattr(metascan.metadata, "artist_info", lambda *a, **k: {})
    monkeypatch.setattr(metascan.metadata, "usable_artist_image",
                        lambda *a, **k: {"url": "http://new"})
    monkeypatch.setattr("app.artcache.start", lambda: True)

    before = set(threading.enumerate())
    assert metascan.start(["images"])
    _join(before)

    conn = db.get_connection()
    url = conn.execute("SELECT image_url FROM artists WHERE id = ?", (artist,)).fetchone()[0]
    conn.close()
    assert url == ("http://new" if replaced else "http://old")


class _YDL:
    """Stands in for yt_dlp.YoutubeDL."""

    def __init__(self, error=None, size=0):
        self.error, self.size, self.calls, self.options = error, size, 0, None

    def __call__(self, options):
        self.options = options
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _go(self):
        self.calls += 1
        if self.error:
            raise self.error

    def extract_info(self, url, download=False):
        self._go()
        return {"url": "http://audio"}

    def download(self, urls):
        self._go()
        if self.size:
            with open(self.options["outtmpl"], "wb") as out:
                out.truncate(self.size)


@pytest.fixture()
def ydl(monkeypatch):
    if not videoaudio.available():
        pytest.skip("yt-dlp not installed")

    def install(**kw):
        fake = _YDL(**kw)
        monkeypatch.setattr(videoaudio.yt_dlp, "YoutubeDL", fake)
        monkeypatch.setattr(videoaudio.ratelimit, "acquire", lambda *a, **k: None)
        return fake

    return install


def _age(db, seconds):
    conn = db.get_connection()
    conn.execute("UPDATE json_cache SET fetched_at = fetched_at - ?", (seconds,))
    conn.commit()
    conn.close()


@pytest.mark.parametrize("call", [videoaudio.audio_url, videoaudio.fetch_file])
def test_stored_failure_is_used_and_expires(db, ydl, call):
    fake = ydl(error=RuntimeError("Video unavailable"))
    assert call("vid") is None
    assert call("vid") is None
    assert fake.calls == 1
    _age(db, 6 * 3600 + 1)
    assert call("vid") is None
    assert fake.calls == 2
    assert fake.options["socket_timeout"] == 15


@pytest.mark.parametrize("call", [videoaudio.audio_url, videoaudio.fetch_file])
def test_timeout_is_not_stored(db, ydl, call):
    fake = ydl(error=RuntimeError("Unable to download webpage: Read timed out."))
    assert call("vid") is None
    assert call("vid") is None
    assert fake.calls == 2


def test_download_is_size_limited(db, ydl):
    fake = ydl(size=30 * 1024 * 1024 + 1)
    assert videoaudio.fetch_file("vid") is None
    assert fake.options["max_filesize"] == 30 * 1024 * 1024
    assert not videoaudio.on_disk("vid")


def test_lock_tables_do_not_grow():
    assert len({id(videoaudio._lock_for(f"v{n}")) for n in range(1000)}) <= 64
    assert len({id(artwork._lock_for(f"k{n}")) for n in range(1000)}) <= 64
    assert videoaudio._lock_for("same") is videoaudio._lock_for("same")


def test_at_most_two_saves_run_at_once(db, monkeypatch):
    release = threading.Event()
    two_running = threading.Event()
    finished = threading.Semaphore(0)
    lock = threading.Lock()
    running, peak, seen = [0], [0], []

    def slow(artist, title):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
            seen.append(title)
            if running[0] == 2:
                two_running.set()
        release.wait(5)
        with lock:
            running[0] -= 1
        finished.release()

    for n in range(6):
        savedaudio.save_async(slow, "a", f"t{n}")
        savedaudio.save_async(slow, "a", f"t{n}")  # already queued: skipped
    assert two_running.wait(5)
    release.set()
    for _ in range(6):
        assert finished.acquire(timeout=5)
    assert peak[0] == 2
    assert sorted(seen) == [f"t{n}" for n in range(6)]
