"""Upcoming feed: date range, owned flag on releases already out."""
from datetime import date, timedelta

from app import main


def test_owned_flag_only_on_released(db, make_artist, make_release):
    aid = make_artist("Clinic")
    past = (date.today() - timedelta(days=3)).isoformat()
    future = (date.today() + timedelta(days=10)).isoformat()
    make_release(aid, "Wild In The Streets", past)
    make_release(aid, "Next One", future)
    db.set_owned(aid, "Wild In The Streets", True)
    items = main.upcoming_between(date.today() - timedelta(days=7), date.today() + timedelta(days=30))
    by_title = {i["title"]: i for i in items}
    assert by_title["Wild In The Streets"]["owned"] is True
    assert "owned" not in by_title["Next One"]


def test_unfollowed_artists_excluded(db, make_artist, make_release):
    aid = make_artist("Somebody", subscription="none")
    make_release(aid, "Quiet Record", date.today().isoformat())
    assert main.upcoming_between(date.today(), date.today()) == []


def test_history_range_param(client, db, make_artist, make_release):
    db.set_setting("discover_history_months", "1")
    aid = make_artist("Clinic")
    make_release(aid, "Old One", (date.today() - timedelta(days=20)).isoformat())
    make_release(aid, "Too Old", (date.today() - timedelta(days=60)).isoformat())
    resp = client.get("/api/upcoming/releases?from=history")
    titles = {r["title"] for r in resp.get_json()["releases"]}
    assert titles == {"Old One"}
