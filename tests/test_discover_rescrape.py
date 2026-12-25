"""Discover sources aren't re-scraped in a loop; "feat." only matches a word."""
import json
import threading
import time
from pathlib import Path

import pytest

from app import discover_feed, exclusives, musicbrainz, plugins
from app.plugins.discovery import common

CASES = json.loads(
    (Path(__file__).resolve().parents[1] / "frontend/src/lib/titleKey.cases.json").read_text()
)
ROW = {"artist": "A", "album": "B"}


class Scraper:
    def __init__(self, *results, delay=0):
        self.results, self.calls, self.delay = list(results), 0, delay

    def __call__(self):
        self.calls += 1
        time.sleep(self.delay)
        result = self.results[min(self.calls, len(self.results)) - 1]
        if isinstance(result, Exception):
            raise result
        return [dict(r) for r in result]


def scrape(scraper, force=False, source="src"):
    return common.cached_scrape(source, force, scraper, enrich_items=False)


def age_attempt(db, source="src"):
    key = f"discover_attempt:{source}"
    attempt = db.get_json_cache(key)
    attempt["last_attempt"] -= common.RETRY_S + 1
    db.set_json_cache(key, attempt)


@pytest.mark.parametrize("empty", [[], RuntimeError("down")])
def test_nothing_keeps_stored_rows(db, empty):
    scrape(Scraper([ROW]), force=True)
    stored = db.get_discover_cache("src")
    scraper = Scraper(empty)
    if isinstance(empty, Exception):
        with pytest.raises(RuntimeError):
            scrape(scraper, force=True)
    else:
        items, cached = scrape(scraper, force=True)
        assert cached and items[0]["artist"] == "A"
    assert db.get_discover_cache("src") == stored
    assert db.get_json_cache("discover_attempt:src")["ok"] is False


@pytest.mark.parametrize("empty", [[], RuntimeError("down")])
def test_no_second_scrape_within_retry_interval(db, empty):
    scraper = Scraper(empty)
    try:
        scrape(scraper)
    except RuntimeError:
        pass
    assert scrape(scraper) == ([], True)
    assert scraper.calls == 1
    age_attempt(db)
    try:
        scrape(scraper)
    except RuntimeError:
        pass
    assert scraper.calls == 2


@pytest.mark.parametrize("force", [False, True])
def test_waiting_callers_do_not_scrape_again(db, force):
    scraper = Scraper([], delay=0.3)
    threads = [threading.Thread(target=scrape, args=(scraper, force)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert scraper.calls == 1


def test_later_force_scrapes_again(db):
    scraper = Scraper([ROW])
    scrape(scraper, force=True)
    scrape(scraper, force=True)
    assert scraper.calls == 2


def test_waiting_forced_caller_sees_the_failure(db):
    scraper = Scraper(RuntimeError("down"), delay=0.3)
    errors = []

    def run():
        try:
            scrape(scraper, True)
        except RuntimeError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert scraper.calls == 1 and len(errors) == 2


def test_feed_does_not_kick_an_empty_source_again(db, monkeypatch):
    kicked = []
    monkeypatch.setattr(discover_feed, "_kick_refresh", lambda key, plugin: kicked.append(key))
    discover_feed.discover_feed()
    key = kicked[0]
    scrape(Scraper([]), force=True, source=key)
    kicked.clear()
    sources, _ = discover_feed.discover_feed()
    assert key not in kicked
    assert next(s for s in sources if s["key"] == key)["stale"] is False


@pytest.mark.parametrize("key,page", [
    ("metacritic", "_fetch_page"), ("aoty", "_fetch_page"),
    ("iing", "_fetch_page"), ("lastfm", "_fetch_page"),
])
def test_older_sources_keep_rows_too(db, monkeypatch, key, page):
    plugin = next(p for p in plugins.get_plugins("discovery") if p.key == key)
    module = __import__(type(plugin).__module__, fromlist=["x"])
    db.set_setting("lastfm_cookie", "c")
    db.set_discover_cache(key, [ROW])
    stored = db.get_discover_cache(key)
    monkeypatch.setattr(module, page, lambda *a: "")
    items, _ = plugin.fetch(force=True)
    assert [i["artist"] for i in items] == ["A"]
    assert db.get_discover_cache(key) == stored
    assert common.recently_attempted(key)


def test_failing_pass_is_not_restarted(db, make_artist, monkeypatch):
    artist = make_artist("A", mbid="m")
    monkeypatch.setattr(exclusives, "_failed", {})
    monkeypatch.setattr(musicbrainz, "cached_discography",
                        lambda mbid: [{"title": "T", "primary_type": "EP"}])
    calls = []

    def boom(*args):
        calls.append(1)
        raise RuntimeError("down")

    monkeypatch.setattr(exclusives, "_compute", boom)
    exclusives.status(artist, fetch=False)
    for _ in range(100):
        if artist not in exclusives._jobs:
            break
        time.sleep(0.02)
    state = exclusives.status(artist, fetch=False)
    assert len(calls) == 1
    assert state["running"] is False and state["message"]


@pytest.mark.parametrize("title,plain", CASES["same"])
def test_credit_is_dropped(title, plain):
    assert exclusives._track_key(title) == exclusives._track_key(plain)


@pytest.mark.parametrize("title,key", CASES["whole"])
def test_words_containing_ft_are_kept(title, key):
    assert exclusives._track_key(title) == key
