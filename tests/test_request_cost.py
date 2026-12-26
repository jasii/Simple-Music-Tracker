"""Page requests don't sit in a rate limit, and the Discover feed and artwork
cache cost no more than they must."""
import os
import sys
import threading
import time

import pytest

from app import artwork, main, maintenance, ratelimit

# app.discover_feed the module: main re-exports a function of the same name.
feed = sys.modules["app.discover_feed"]

URL = "https://api.deezer.com/x"


@pytest.fixture()
def slow_service():
    """A service told to wait 60s."""
    ratelimit._buckets.clear()
    ratelimit.back_off(URL, 60)
    yield
    ratelimit._buckets.clear()


def test_a_page_request_does_not_wait_out_a_long_pause(slow_service, monkeypatch):
    slept = []
    monkeypatch.setattr(ratelimit.time, "sleep", slept.append)
    ratelimit.acquire(URL)   # a background job waits
    assert slept and slept[-1] > 55
    with main.app.test_request_context():
        for wait in (None, 120):
            with pytest.raises(ratelimit.Throttled):
                ratelimit.acquire(URL, max_wait=wait)
    assert len(slept) == 1


def test_limits_inside_and_outside_a_request():
    assert ratelimit._limit(None) == 120
    assert ratelimit._limit(60) == 60
    with main.app.test_request_context():
        assert ratelimit._limit(None) == 15
        assert ratelimit._limit(60) == 20
        assert ratelimit._limit(5) == 5
        helper = ratelimit.carry(lambda: ratelimit._limit(None))
    got = []
    thread = threading.Thread(target=lambda: got.append(helper()))
    thread.start()
    thread.join()
    assert got == [15]


def test_throttled_route_says_try_again(client, make_artist, monkeypatch):
    def busy(mbid):
        raise ratelimit.Throttled("musicbrainz.org", 30)

    monkeypatch.setattr("app.musicbrainz.lookup_artist", busy)
    resp = client.post("/api/artists/add",
                       json={"link": "11111111-1111-1111-1111-111111111111"})
    assert resp.status_code == 503
    assert resp.headers["Retry-After"] == "30"
    assert "Try again" in resp.get_json()["error"]


def test_feed_is_built_once_until_something_changes(client, db, make_artist, monkeypatch):
    db.set_discover_cache("metacritic", [{"artist": "Bibio", "album": "Phantom",
                                          "normalized_date": "2030-01-01"}])
    db.set_setting("discover_last_visit", "1")
    builds = []
    real = feed._build
    monkeypatch.setattr(feed, "_build", lambda c: builds.append(1) or real(c))
    monkeypatch.setattr(feed, "_kick_refresh", lambda *a: None)
    feed.forget_built()

    def unseen():
        return client.get("/api/discover/unseen").get_json()["count"]

    assert [unseen() for _ in range(10)] == [1] * 10
    assert len(builds) == 1
    db.set_setting("discover_last_visit", "2")   # a visit changes nothing built
    unseen()
    assert len(builds) == 1

    make_artist("Bibio")
    assert unseen() == 1
    assert len(builds) == 2
    db.add_wishlist("Bibio", "Phantom")
    unseen()
    assert len(builds) == 3
    db.add_discover_ignore("Bibio")
    assert unseen() == 0
    assert len(builds) == 4


def test_old_history_keeps_its_first_seen_dates(db):
    conn = db.get_connection()
    try:
        conn.execute("DROP TABLE discover_history")
        conn.execute(
            "CREATE TABLE discover_history (source TEXT NOT NULL, item_key TEXT NOT NULL, "
            "release_date TEXT, first_seen REAL NOT NULL, last_seen REAL NOT NULL, "
            "payload TEXT NOT NULL, PRIMARY KEY (source, item_key))")
        for source, seen in (("a", 200.0), ("b", 100.0)):
            conn.execute(
                "INSERT INTO discover_history VALUES (?, 'k', NULL, ?, ?, ?)",
                (source, seen, seen, '{"artist": "Björk", "album": "Début"}'))
        conn.commit()
    finally:
        conn.close()
    db.init_db()
    db.init_db()
    assert db.discover_first_seen() == {("björk", "début"): 100.0}
    conn = db.get_connection()
    try:
        plan = " ".join(r["detail"] for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT artist_key, album_key, MIN(first_seen) "
            "FROM discover_history GROUP BY artist_key, album_key"))
    finally:
        conn.close()
    assert "idx_discover_history_seen" in plan


def test_pruning_drops_least_recently_used_but_never_kept(db, make_artist):
    make_artist("Bibio")
    kept = "http://img.example.com/kept.jpg"
    conn = db.get_connection()
    try:
        conn.execute("UPDATE artists SET image_url = ?", (kept,))
        conn.commit()
    finally:
        conn.close()
    now = time.time()

    def put(name, used_days_ago, saved_days_ago=30):
        path = artwork.path_for(f"http://img.example.com/{name}.jpg")
        with open(path, "wb") as fh:
            fh.write(b"x" * 300 * 1024)
        os.utime(path, (now - used_days_ago * 86400, now - saved_days_ago * 86400))
        return path

    paths = {"kept": put("kept", 29), "oldest": put("oldest", 20),
             "newer": put("newer", 10), "shown": put("shown", 25),
             "new": put("new", 1, saved_days_ago=1)}
    artwork.touch(paths["shown"])
    db.set_setting("art_cache_max_mb", "0")
    assert maintenance.prune_art() == 0
    db.set_setting("art_cache_max_mb", "1")   # 1500 KB stored, 1024 allowed
    maintenance.prune_art()
    left = {name for name, path in paths.items() if os.path.exists(path)}
    # The two used longest ago go; showing one moved it to the back of the line.
    assert left == {"kept", "new", "shown"}


def test_a_source_with_no_time_to_answer_is_not_remembered_as_a_miss(monkeypatch):
    from app import similar
    from app.plugins import metadata as registry

    class Source:
        key = "fake"
        answer = None

        def artist_info(self, name, artist_id=None, cached_only=False):
            if self.answer is None:
                raise ratelimit.Throttled("fake", 60)
            return self.answer

        def artist_images(self, name, artist_id=None, cached_only=False):
            return []

    source = Source()
    monkeypatch.setattr(registry, "sources", lambda _capability: [source])
    assert similar.artist_info("Throttled Act")["bio"] is None
    source.answer = {"bio": "Found later."}
    assert similar.artist_info("Throttled Act")["bio"] == "Found later."


def test_a_page_does_not_add_up_the_waits_of_its_calls(monkeypatch):
    """Two services that each ask for 12s are not a 24s page."""
    ratelimit._buckets.clear()
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "time", lambda: now[0])
    monkeypatch.setattr(ratelimit.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    with main.app.test_request_context():
        ratelimit.back_off("https://one.example/", 12)
        ratelimit.acquire("https://one.example/")
        assert now[0] == 1012
        ratelimit.back_off("https://two.example/", 12)
        with pytest.raises(ratelimit.Throttled):
            ratelimit.acquire("https://two.example/")
        # The threads it waits for share the same allowance.
        with pytest.raises(ratelimit.Throttled):
            ratelimit.carry(ratelimit.acquire)("https://two.example/")
    with main.app.test_request_context():   # the next page starts afresh
        ratelimit.acquire("https://two.example/")
    ratelimit._buckets.clear()


def test_a_discography_that_takes_too_long_goes_to_the_worker(client, make_artist, monkeypatch):
    artist_id = make_artist("Johann", mbid="11111111-1111-1111-1111-111111111111")

    def busy(*_a, **_k):
        raise ratelimit.Throttled("musicbrainz.org", 30)

    queued = []
    monkeypatch.setattr("app.musicbrainz.fetch_discography", busy)
    monkeypatch.setattr("app.tracker.enqueue_artist", lambda i, front=False: queued.append(i))
    resp = client.get(f"/api/artists/{artist_id}/discography")
    assert resp.status_code == 503 and "background" in resp.get_json()["error"]
    assert queued == [artist_id]


def test_waiting_for_another_threads_lookup_counts_as_the_pages_wait(monkeypatch):
    assert ratelimit.patience(25) == 25   # a background job
    now = [1000.0]
    monkeypatch.setattr(ratelimit.time, "time", lambda: now[0])
    with main.app.test_request_context():
        assert ratelimit.patience(25) == ratelimit.REQUEST_WAIT_CAP
        now[0] += 18
        assert ratelimit.patience(25) == 2
        assert ratelimit._limit(None) == 2
