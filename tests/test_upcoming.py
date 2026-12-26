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


def test_partial_dates_that_start_within_the_year_ahead_are_listed(client, make_artist, make_release):
    aid = make_artist("Clinic")
    edge = date.today() + timedelta(days=366)
    make_release(aid, "Some Time That Year", str(edge.year))
    make_release(aid, "Some Time That Month", f"{edge:%Y-%m}")
    make_release(aid, "The Year After", str(edge.year + 1))
    make_release(aid, "The Day After", (edge + timedelta(days=1)).isoformat())
    titles = {r["title"] for r in client.get("/api/upcoming/releases").get_json()["releases"]}
    assert titles == {"Some Time That Year", "Some Time That Month"}
    # An explicit range stays exact.
    url = f"/api/upcoming/releases?from={date.today()}&to={date(edge.year, 12, 30)}"
    titles = {r["title"] for r in client.get(url).get_json()["releases"]}
    assert "Some Time That Year" not in titles
