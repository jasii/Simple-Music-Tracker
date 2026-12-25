"""Partial release dates: a month or year is only out once it has ended."""
from datetime import date, datetime

import pytest

from app import calendar_feed, dates, grabber, tracker, upcoming, wishlist
from app.plugins import notifier


@pytest.mark.parametrize("value, precision, first, last", [
    ("2027-03-14", "day", date(2027, 3, 14), date(2027, 3, 14)),
    ("2027-03", "month", date(2027, 3, 1), date(2027, 3, 31)),
    ("2027", "year", date(2027, 1, 1), date(2027, 12, 31)),
    ("2028-02", "month", date(2028, 2, 1), date(2028, 2, 29)),
    ("2027-02", "month", date(2027, 2, 1), date(2027, 2, 28)),
    ("2027-12", "month", date(2027, 12, 1), date(2027, 12, 31)),
    ("", None, None, None),
    (None, None, None, None),
    ("TBA", None, None, None),
    ("17 Jun 2026", None, None, None),
    ("2027-13", None, None, None),
    ("2027-02-30", None, None, None),
    ("????-03-14", None, None, None),
])
def test_precisions(value, precision, first, last):
    assert dates.parse(value) == (first, precision)
    assert dates.earliest(value) == first
    assert dates.latest(value) == last


def test_is_out_and_label():
    assert not dates.is_out("2027-03", date(2027, 3, 30))
    assert dates.is_out("2027-03", date(2027, 3, 31))
    assert not dates.is_out("2027", date(2027, 12, 30))
    assert dates.is_out("2027", date(2027, 12, 31))
    assert not dates.is_out("garbage", date(2027, 1, 1))
    assert dates.label("2027-03-04") == "4 March 2027"
    assert dates.label("2027-03") == "March 2027"
    assert dates.label("2027") == "2027"
    assert dates.label("") is None


def _clock(monkeypatch, module, today):
    class Fixed(date):
        @classmethod
        def today(cls):
            return today

    monkeypatch.setattr(module, "date", Fixed)


# (today, whether a "2027-03" release is out by then)
MOMENTS = [(date(2027, 2, 28), False), (date(2027, 3, 1), False),
           (date(2027, 3, 30), False), (date(2027, 3, 31), True),
           (date(2027, 4, 5), True)]


@pytest.mark.parametrize("today, out", MOMENTS)
def test_grab_waits_for_end_of_month(db, make_artist, make_release, monkeypatch, today, out):
    make_release(make_artist("Clinic", subscription="notify"), "Someday", "2027-03")
    _clock(monkeypatch, grabber, today)
    assert [i["title"] for i in grabber.pending()] == (["Someday"] if out else [])


def test_grab_age_counts_from_end_of_month(db, make_artist, make_release, monkeypatch):
    db.set_setting("autograb_max_age_days", "10")
    make_release(make_artist("Clinic", subscription="notify"), "Someday", "2027-03")
    _clock(monkeypatch, grabber, date(2027, 4, 10))
    assert len(grabber.pending()) == 1
    _clock(monkeypatch, grabber, date(2027, 4, 11))
    assert grabber.pending() == []


@pytest.mark.parametrize("today, out", MOMENTS)
def test_wanted_waits_for_end_of_month(db, monkeypatch, today, out):
    sent = []

    class Fake:
        key = label = "fake"

        def send(self, *a, **k):
            sent.append(a)

    monkeypatch.setattr(notifier, "subscribers", lambda event: [Fake()])
    _clock(monkeypatch, db, date(2027, 1, 1))
    db.add_wishlist("Clinic", "Someday", release_date="2027-03")
    _clock(monkeypatch, wishlist, today)
    assert wishlist.run_due() == (1 if out else 0)
    assert len(sent) == (1 if out else 0)


@pytest.mark.parametrize("today, out", MOMENTS)
def test_wanted_saved_partial_date_keeps_its_reminder(db, monkeypatch, today, out):
    _clock(monkeypatch, db, today)
    row = db.add_wishlist("Clinic", "Someday", release_date="2027-03")
    assert (row["notified_at"] is not None) is out


@pytest.mark.parametrize("today, out", MOMENTS)
def test_announce_waits_for_end_of_month(db, make_artist, make_release, monkeypatch, today, out):
    db.set_setting("webhook_url", "http://10.0.0.5/hook")
    db.set_setting("webhook_trigger", "before_release")
    db.set_setting("webhook_lead_value", "0")
    make_release(make_artist("Clinic", subscription="notify"), "Someday", "2027-03")
    messages = []
    monkeypatch.setattr(tracker.webhooks, "fire", lambda *a: (True, "ok"))
    monkeypatch.setattr(notifier, "subscribers",
                        lambda event: [type("Fake", (), {"key": "fake"})()])
    monkeypatch.setattr(notifier, "notify", lambda event, title, message, **k:
                        messages.append(message) or {"fake": True})
    noon = datetime(today.year, today.month, today.day, 12).timestamp()
    monkeypatch.setattr(tracker.time, "time", lambda: noon)
    assert tracker.process_pending_webhooks() == (1 if out else 0)
    assert messages == (["Album out March 2027."] if out else [])


def test_upcoming_sorts_partial_dates_last(db, make_artist, make_release, monkeypatch):
    aid = make_artist("Clinic")
    make_release(aid, "Year", "2027")
    make_release(aid, "Month", "2027-03")
    make_release(aid, "Last Day", "2027-03-31")
    make_release(aid, "Mid", "2027-03-14")
    _clock(monkeypatch, upcoming, date(2027, 3, 20))
    items = upcoming.upcoming_between(date(2027, 3, 1), date(2027, 12, 31))
    assert [(i["title"], i["normalized_date"], i["date_precision"]) for i in items] == [
        ("Mid", "2027-03-14", "day"), ("Last Day", "2027-03-31", "day"),
        ("Month", "2027-03-31", "month"), ("Year", "2027-12-31", "year")]
    assert "owned" not in items[2]  # not out yet
    assert [i["title"] for i in upcoming._query_upcoming("month")] == ["Last Day", "Month"]


def test_upcoming_all_route(client, db, make_artist, make_release):
    make_release(make_artist("Clinic"), "Far Off", "2999")
    item = client.get("/api/upcoming?window=all").get_json()["releases"][0]
    assert (item["normalized_date"], item["date_precision"]) == ("2999-12-31", "year")


def test_calendar_leaves_partial_dates_out(db, make_artist, make_release):
    aid = make_artist("Clinic")
    make_release(aid, "Whole Year", "2999")
    make_release(aid, "Whole Month", "2999-03")
    make_release(aid, "One Day", "2999-03-14")
    feed = calendar_feed.build()
    assert "One Day" in feed
    assert "Whole" not in feed
