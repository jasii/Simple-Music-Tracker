"""Discover feed: one row per record, however the sources spell it."""
from app import main


def _item(source, artist, album, **kw):
    return {"source": source, "source_label": source, "artist": artist, "album": album, **kw}


def test_apostrophe_variants_merge():
    rows = main._merge_discover_items([
        _item("iing", "Wishy", "Nature's Pill", normalized_date="2026-10-02"),
        _item("kexp", "Wishy", "Nature’s Pill", normalized_date="2026-10-02"),
    ])
    assert len(rows) == 1
    assert {s["key"] for s in rows[0]["sources"]} == {"iing", "kexp"}


def test_same_day_hype_machine_posts_fold():
    posts = [
        _item("hypem", "Drunken Sailor Records", title, normalized_date="2026-11-12",
              context=f"“{title}” posted by 12XU", songs=[{"title": title, "hypem": i}])
        for i, title in enumerate(["A", "B", "C"])
    ]
    rows = main._merge_discover_items(posts)
    assert len(rows) == 1
    assert [s["title"] for s in rows[0]["songs"]] == ["A", "B", "C"]
    assert "posted by 12XU" in rows[0]["context"]


def test_stale_kexp_session_rows_dropped():
    rows = main._merge_discover_items([
        _item("kexp", "Lástima", "Live on KEXP"),
        _item("kexp", "Lástima", "Sin Sol"),
    ])
    assert [r["album"] for r in rows] == ["Sin Sol"]


def test_different_records_stay_apart():
    rows = main._merge_discover_items([
        _item("kexp", "Chalk", "Crystalpunk"),
        _item("kexp", "Chalk", "Heaven / Hell"),
    ])
    assert len(rows) == 2
