"""Announcements retry per channel and go out once; grab passes don't overlap."""
import threading

import pytest
import requests

from app import downloads, grabber, tracker
from app.plugins import notifier


class Ntfy:
    key = label = "ntfy"

    def __init__(self):
        self.fail, self.tries = 0, 0

    def send(self, *a, **k):
        self.tries += 1
        if self.tries <= self.fail:
            raise RuntimeError("down")


@pytest.fixture()
def clock(monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr(tracker.time, "time", lambda: now[0])
    return now


@pytest.fixture()
def channels(db, monkeypatch):
    """A webhook that answers as told, and one notifier."""
    ntfy, hook = Ntfy(), {"ok": True, "tries": 0}

    def fire(artist, release):
        hook["tries"] += 1
        return hook["ok"], "500"

    monkeypatch.setattr(tracker.webhooks, "fire", fire)
    monkeypatch.setattr(notifier, "subscribers", lambda event: [ntfy])
    db.set_setting("webhook_url", "http://10.0.0.5/hook")
    return hook, ntfy


def _rows(db, sql):
    conn = db.get_connection()
    try:
        return [dict(r) for r in conn.execute(sql)]
    finally:
        conn.close()


def _release(make_artist, make_release, date="2020-01-01"):
    aid = make_artist("Clinic", subscription="notify")
    make_release(aid, "Someday", date, mbid="rg1")
    return aid


def test_only_the_failed_webhook_is_retried(db, make_artist, make_release, channels, clock):
    hook, ntfy = channels
    hook["ok"] = False
    _release(make_artist, make_release)
    assert tracker.process_pending_webhooks() == 0
    assert _rows(db, "SELECT notified FROM releases") == [{"notified": 0}]
    clock[0] += 899
    tracker.process_pending_webhooks()
    assert (hook["tries"], ntfy.tries) == (1, 1)
    hook["ok"] = True
    clock[0] += 1
    assert tracker.process_pending_webhooks() == 1
    assert tracker.process_pending_webhooks() == 0
    assert (hook["tries"], ntfy.tries) == (2, 1)


def test_gives_up_after_ten_tries(db, make_artist, make_release, channels, clock):
    hook, ntfy = channels
    hook["ok"], ntfy.fail = False, 99
    _release(make_artist, make_release)
    for _ in range(15):
        assert tracker.process_pending_webhooks() == 0
        clock[0] += 24 * 3600
    assert (hook["tries"], ntfy.tries) == (10, 10)
    assert _rows(db, "SELECT notified FROM releases") == [{"notified": 1}]


def _while_blocked(monkeypatch, module, name, call):
    """Start *call*, hold it inside ``module.name``, and run a second one."""
    entered, go, calls = threading.Event(), threading.Event(), []

    def slow(*a, **k):
        calls.append(a)
        entered.set()
        go.wait(5)
        return (True, "200") if name == "fire" else {"sent": True}

    monkeypatch.setattr(module, name, slow)
    first = threading.Thread(target=call)
    first.start()
    try:
        assert entered.wait(5)
        assert call() == {"running": True}
    finally:
        go.set()
        first.join(5)
    call()
    return calls


def test_two_senders_send_once(db, make_artist, make_release, channels, monkeypatch):
    _release(make_artist, make_release)
    calls = _while_blocked(monkeypatch, tracker.webhooks, "fire",
                           tracker.process_pending_webhooks)
    assert len(calls) == 1 and channels[1].tries == 1


def test_two_grab_passes_grab_once(db, make_artist, make_release, monkeypatch):
    db.set_setting("autograb_enabled", "true")
    db.set_setting("autograb_max_age_days", "100000")
    _release(make_artist, make_release)
    assert len(_while_blocked(monkeypatch, grabber, "grab", grabber.run_pass)) == 1


def test_narrowing_then_widening_types_sends_nothing_again(
        client, db, make_artist, make_release, channels, monkeypatch):
    hook, ntfy = channels
    aid = _release(make_artist, make_release)
    tracker.process_pending_webhooks()
    monkeypatch.setattr(tracker, "enqueue_artist", lambda *a, **k: True)
    url = f"/api/artists/{aid}/monitor-types"
    assert client.post(url, json={"types": ["ep"]}).status_code == 200
    assert _rows(db, "SELECT * FROM releases") == []
    client.post(url, json={"types": ["album", "ep"]})

    release = {"mbid": "rg1", "title": "Someday", "release_date": "2020-01-01",
               "primary_type": "Album", "image_url": None}
    monkeypatch.setattr(tracker.metadata, "artist_info", lambda *a, **k: None)
    monkeypatch.setattr(tracker.musicbrainz, "find_upcoming",
                        lambda *a, **k: (None, [release]))
    monkeypatch.setattr(tracker, "warm_art_async", lambda urls: None)
    monkeypatch.setattr(grabber, "run_pass_async", lambda: None)
    assert tracker.refresh_artist(aid)["notified"] == 0
    assert _rows(db, "SELECT notified FROM releases") == [{"notified": 1}]
    assert (hook["tries"], ntfy.tries) == (1, 1)


def test_one_failing_grab_does_not_stop_the_pass(db, make_artist, make_release, monkeypatch):
    db.set_setting("autograb_max_age_days", "100000")
    aid = make_artist("Clinic", subscription="notify")
    for title, day in (("Broken", "2020-01-03"), ("Missing", "2020-01-02"),
                       ("Fine", "2020-01-01")):
        make_release(aid, title, day)

    def grab(artist, title, **k):
        if title == "Broken":
            raise requests.ConnectionError("no route")
        if title == "Missing":
            return {"error": "no copy", "not_found": True}
        return {"sent": True, "client": "fake"}

    monkeypatch.setattr(grabber, "grab", grab)
    result = grabber.run_pass(force=True)
    assert (result["sent"], result["failed"]) == (1, 2)
    assert {r["title"]: r["status"] for r in _rows(db, "SELECT * FROM grab_log")} == {
        "Broken": "error", "Missing": "not_found", "Fine": "sent"}


@pytest.mark.parametrize("error, not_found", [(downloads.NotFound("none"), True),
                                              (RuntimeError("unreachable"), False)])
def test_grab_tells_a_miss_from_a_fault(db, monkeypatch, error, not_found):
    class Client:
        key = label = "fake"

        def search_release(self, *a):
            raise error

    monkeypatch.setattr(grabber, "client_priority", lambda: [Client()])
    monkeypatch.setattr(grabber, "_skip_in_client", lambda: False)
    assert grabber.grab("Clinic", "Someday")["not_found"] is not_found
