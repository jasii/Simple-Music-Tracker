"""Caches must not keep a value read before an invalidate, and the hot
lookups must use an index."""
import pytest

from app import auth, db, gaps


def _during_connection(monkeypatch, action):
    """Run *action* once, after the next query's rows are read and before
    the caller gets to store them."""
    real = db.get_connection
    pending = [action]

    class Conn:
        def __init__(self):
            self.conn = real()

        def execute(self, *args):
            rows = self.conn.execute(*args).fetchall()
            if pending:
                monkeypatch.setattr(db, "get_connection", real)
                pending.pop()()
            return Rows(rows)

        def close(self):
            self.conn.close()

    class Rows(list):
        def fetchall(self):
            return list(self)

        def fetchone(self):
            return self[0]

    monkeypatch.setattr(db, "get_connection", Conn)


def test_setting_written_during_load_is_seen_next(db, monkeypatch):
    db.invalidate_settings_cache()
    _during_connection(monkeypatch, lambda: db.set_setting("webhook_url", "new"))
    db.get_setting("webhook_url")
    assert db.get_setting("webhook_url") == "new"


def test_user_added_during_count_is_seen_next(db, monkeypatch):
    auth.invalidate()
    _during_connection(monkeypatch, lambda: auth.create_user("joe", "correct horse battery"))
    auth.user_count()
    assert auth.user_count() == 1


def test_set_settings_invalidates_once(db, client, monkeypatch):
    calls = []
    real = db.invalidate_settings_cache
    monkeypatch.setattr(db, "invalidate_settings_cache", lambda: (calls.append(1), real()))
    res = client.post("/api/settings", json={
        "webhook_trigger": "before_release", "webhook_lead_value": "3",
        "webhook_lead_unit": "weeks"})
    assert res.status_code == 200
    assert len(calls) == 1
    assert db.get_setting("webhook_lead_value") == "3"
    assert db.get_setting("webhook_lead_unit") == "weeks"


def _plan(sql, args):
    conn = db.get_connection()
    try:
        return " ".join(r["detail"] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))
    finally:
        conn.close()


@pytest.mark.parametrize("sql", [
    "SELECT artist_id FROM library_gaps WHERE mbid = ?",
    "SELECT title FROM library_gaps WHERE artist_id = ?",
    "SELECT artist_id FROM releases WHERE mbid = ?",
])
def test_lookup_uses_an_index(db, sql):
    plan = _plan(sql, (1,))
    assert "USING" in plan and "INDEX" in plan and "SCAN" not in plan, plan


def test_prefix_lookup_uses_an_index(db):
    plan = _plan("SELECT payload FROM json_cache WHERE " + db.PREFIX_WHERE,
                 db.prefix_range("exclusives:"))
    assert "USING INDEX" in plan, plan


def test_prefix_range_matches_the_prefix_only(db):
    for key in ("exclusives:1", "exclusives:2", "exclusives;", "exclusive", "other:1"):
        db.set_json_cache(key, {"covered": ["x"]})
    assert set(gaps._covered_maps()) == {1, 2}
