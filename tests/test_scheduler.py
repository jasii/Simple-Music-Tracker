"""One failing job doesn't stop the rest, and Wanted retries what failed."""
import threading

import pytest

from app import discover_feed, grabber, scheduler, wishlist
from app.plugins import notifier


def _task(key):
    return next(t for t in scheduler.get_tasks() if t["key"] == key)


def test_a_failing_job_does_not_stop_the_next(monkeypatch):
    ran = []

    def boom(state):
        raise ValueError("boom")

    monkeypatch.setattr(scheduler, "_JOBS", (("artists", boom),
                                             ("discover", lambda s: ran.append(1))))
    scheduler._tick({})
    scheduler._tick({})
    assert ran == [1, 1]
    assert _task("artists")["last_error"] == "boom"
    assert _task("discover")["last_error"] is None
    # Not due: the error stays on show. A good run clears it.
    scheduler._guard("artists", lambda s: False, {})
    assert _task("artists")["last_error"] == "boom"
    scheduler._guard("artists", lambda s: None, {})
    assert _task("artists")["last_error"] is None


def test_failed_check_still_snapshots(monkeypatch):
    taken = []

    def check():
        raise OSError("bad disk")

    monkeypatch.setattr(scheduler.dbhealth, "check", check)
    monkeypatch.setattr(scheduler.dbhealth, "snapshot", lambda: taken.append(1))
    scheduler._guard("dbhealth", scheduler._check_database, {})
    assert taken == [1]
    assert _task("dbhealth")["last_error"] == "bad disk"
    scheduler._set_error("dbhealth", None)


def test_dead_thread_is_replaced(client, monkeypatch):
    stop = threading.Event()
    monkeypatch.setattr(scheduler, "_thread", None)
    monkeypatch.setattr(scheduler, "_loop", lambda: None)
    scheduler.start()
    first = scheduler._thread
    first.join(5)
    assert client.get("/api/health").get_json()["scheduler_alive"] is False

    monkeypatch.setattr(scheduler, "_loop", stop.wait)
    scheduler.start()
    second = scheduler._thread
    scheduler.start()
    try:
        assert second is not first and scheduler._thread is second
        assert client.get("/api/health").get_json()["scheduler_alive"] is True
    finally:
        stop.set()
        second.join(5)


def test_scheduled_discover_goes_through_kick_refresh(monkeypatch):
    class Source:
        key = "fake"

        def configured(self):
            return True

    source, kicked = Source(), []
    monkeypatch.setattr(scheduler.plugins, "get_plugins", lambda kind: [source])
    monkeypatch.setattr(discover_feed, "_kick_refresh", lambda key, p: kicked.append((key, p)))
    monkeypatch.setattr(scheduler.critics, "refresh_async", lambda: None)
    scheduler._refresh_discover({"started": 0.0})
    assert kicked == [("fake", source)]


class Target:
    def __init__(self, key, fail=0):
        self.key = self.label = key
        self.fail, self.tries, self.sent = fail, 0, 0

    def send(self, *a, **k):
        self.tries += 1
        if self.tries <= self.fail:
            raise RuntimeError("down")
        self.sent += 1


@pytest.fixture()
def clock(monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr(wishlist.time, "time", lambda: now[0])
    return now


def _save(db):
    row = db.add_wishlist("Clinic", "Someday", release_date="2999-01-01")
    conn = db.get_connection()
    conn.execute("UPDATE wishlist SET release_date = '2000-01-01' WHERE id = ?", (row["id"],))
    conn.commit()
    conn.close()


def _row(db):
    return db.list_wishlist()[0]


def test_failed_reminder_is_retried_and_sent_once(db, monkeypatch, clock):
    good, bad = Target("good"), Target("bad", fail=4)
    monkeypatch.setattr(notifier, "subscribers", lambda event: [good, bad])
    _save(db)
    assert wishlist.run_due() == 1
    for delay in (900, 3600, 6 * 3600, 24 * 3600):
        assert _row(db)["notified_at"] is None
        assert _row(db)["last_error"] == "bad: down"
        clock[0] += delay - 1
        assert wishlist.run_due() == 0
        clock[0] += 1
        assert wishlist.run_due() == 1
    row = _row(db)
    assert (good.sent, bad.sent) == (1, 1)
    assert row["notified_at"] is not None
    assert (row["attempts"], row["next_attempt_at"], row["last_error"]) == (0, None, None)
    assert wishlist.run_due() == 0


def test_gives_up_after_ten_tries(db, monkeypatch, clock):
    bad = Target("bad", fail=99)
    monkeypatch.setattr(notifier, "subscribers", lambda event: [bad])
    _save(db)
    for _ in range(15):
        wishlist.run_due()
        clock[0] += 24 * 3600
    assert bad.tries == 10
    assert (_row(db)["attempts"], _row(db)["last_error"]) == (10, "bad: down")
    assert _row(db)["notified_at"] is None


def test_failed_grab_is_retried_without_a_second_reminder(db, monkeypatch, clock):
    good = Target("good")
    results = [{"error": "no copy"}, {"sent": True}]
    monkeypatch.setattr(notifier, "subscribers", lambda event: [good])
    monkeypatch.setattr(grabber, "grab", lambda *a, **k: results.pop(0))
    db.set_setting(wishlist.AUTOGRAB_SETTING, "true")
    _save(db)
    wishlist.run_due()
    assert _row(db)["last_error"] == "no copy"
    assert _row(db)["grabbed_at"] is None
    clock[0] += 900
    wishlist.run_due()
    assert good.sent == 1 and not results
    assert _row(db)["grabbed_at"] is not None
    assert wishlist.run_due() == 0


def test_only_one_run_at_a_time(db, monkeypatch):
    inside, release = threading.Event(), threading.Event()

    class Slow(Target):
        def send(self, *a, **k):
            inside.set()
            release.wait(5)
            super().send()

    slow = Slow("slow")
    monkeypatch.setattr(notifier, "subscribers", lambda event: [slow])
    _save(db)
    thread = threading.Thread(target=wishlist.run_due)
    thread.start()
    assert inside.wait(5)
    assert wishlist.run_due() == 0
    release.set()
    thread.join(5)
    assert slow.sent == 1


def test_old_wishlist_table_gains_the_columns(db):
    conn = db.get_connection()
    for col in ("attempts", "next_attempt_at", "last_error", "sent_targets"):
        conn.execute(f"ALTER TABLE wishlist DROP COLUMN {col}")
    conn.commit()
    conn.close()
    db.init_db()
    db.init_db()
    db.add_wishlist("Clinic", "Someday")
    assert _row(db)["attempts"] == 0
