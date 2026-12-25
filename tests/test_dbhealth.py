"""Database health check, json_cache repair and daily snapshots."""

import os
import sqlite3

import pytest

from app import dbhealth


@pytest.fixture(autouse=True)
def clean_state():
    dbhealth.reset()
    yield
    dbhealth.reset()


def _raw(db):
    conn = sqlite3.connect(db.DB_PATH)
    conn.isolation_level = None
    return conn


def _break_unique_index(db, table, rows):
    """Insert *rows* behind the back of *table*'s primary key index.

    With the key and its index taken out of the schema, the inserts skip the
    index; putting both back leaves a table with duplicates and a short index.
    """
    index = f"sqlite_autoindex_{table}_1"
    conn = _raw(db)
    table_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
    entry = conn.execute("SELECT type, name, tbl_name, rootpage, sql FROM sqlite_master "
                         "WHERE name = ?", (index,)).fetchone()
    conn.execute("PRAGMA writable_schema = ON")
    conn.execute("UPDATE sqlite_master SET sql = ? WHERE name = ?",
                 (table_sql.replace("PRIMARY KEY", ""), table))
    conn.execute("DELETE FROM sqlite_master WHERE name = ?", (index,))
    conn.close()
    conn = _raw(db)
    for row in rows:
        conn.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(row))})", row)
    conn.execute("PRAGMA writable_schema = ON")
    conn.execute("UPDATE sqlite_master SET sql = ? WHERE name = ?", (table_sql, table))
    conn.execute("INSERT INTO sqlite_master VALUES (?, ?, ?, ?, ?)", entry)
    conn.close()


def _damage_cache(db):
    db.set_json_cache("a", "old")
    db.set_json_cache("b", "keep")
    _break_unique_index(db, "json_cache", [("a", 4e9, '"new"')])


def _backups(prefix="tracker-"):
    try:
        return sorted(n for n in os.listdir(dbhealth.backup_dir()) if n.startswith(prefix))
    except FileNotFoundError:
        return []


def test_healthy_database(db):
    assert dbhealth.check() == []
    status = dbhealth.status()
    assert status["ok"] is True and status["damaged"] == [] and status["checked_at"]


def test_repairs_json_cache_and_keeps_the_rest(db, make_artist):
    make_artist("Kept")
    _damage_cache(db)
    assert dbhealth.check() == ["json_cache"]
    assert dbhealth.status()["ok"] is False

    assert dbhealth.repair_json_cache() is True

    status = dbhealth.status()
    assert status["ok"] is True and status["damaged"] == []
    assert status["repaired"] == ["json_cache"]
    assert db.get_json_cache("a") == "new"
    assert db.get_json_cache("b") == "keep"
    conn = db.get_connection()
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM json_cache").fetchone()[0] == 2
        assert conn.execute("SELECT name FROM artists").fetchone()[0] == "Kept"
    finally:
        conn.close()
    assert len(_backups("tracker-damaged-")) == 1


def test_only_one_damaged_copy_is_kept(db):
    os.makedirs(dbhealth.backup_dir())
    old = os.path.join(dbhealth.backup_dir(), "tracker-damaged-20000101-000000.db")
    open(old, "w").close()
    _damage_cache(db)
    dbhealth.startup()
    assert len(_backups("tracker-damaged-")) == 1
    assert not os.path.exists(old)


def test_damage_elsewhere_changes_nothing(db):
    db.set_setting("some_key", "1")
    _damage_cache(db)
    _break_unique_index(db, "settings", [("some_key", "2")])
    assert sorted(dbhealth.check()) == ["json_cache", "settings"]

    assert dbhealth.repair_json_cache() is False

    assert dbhealth.status()["ok"] is False
    assert dbhealth.status()["repaired"] == []
    assert _backups("tracker-damaged-") == []
    conn = _raw(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM json_cache NOT INDEXED").fetchone()[0] == 3
    finally:
        conn.close()


def test_snapshot_is_a_healthy_copy(db, make_artist):
    make_artist("Kept")
    dbhealth.check()
    path = dbhealth.snapshot()
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT name FROM artists").fetchone()[0] == "Kept"
    finally:
        conn.close()
    assert dbhealth.status()["last_snapshot"]
    assert dbhealth.status()["snapshot_error"] is None


def _old_snapshots(*days):
    os.makedirs(dbhealth.backup_dir(), exist_ok=True)
    for day in days:
        open(os.path.join(dbhealth.backup_dir(), f"tracker-2000-01-{day}.db"), "w").close()


def test_snapshot_with_an_index_mismatch_is_refused(db):
    conn = _raw(db)
    conn.execute("CREATE TABLE probe (a, b)")
    conn.execute("CREATE INDEX probe_index ON probe (a)")
    conn.execute("INSERT INTO probe VALUES (1, 2)")
    # The index now claims to cover b but holds a's values: only the full
    # integrity check compares the two.
    conn.execute("PRAGMA writable_schema = ON")
    conn.execute("UPDATE sqlite_master SET sql = 'CREATE INDEX probe_index ON probe (b)' "
                 "WHERE name = 'probe_index'")
    conn.close()
    assert dbhealth.check() == []  # quick_check lets it through

    with pytest.raises(dbhealth.SnapshotError, match="integrity check"):
        dbhealth.snapshot()
    assert _backups() == []


def test_a_locked_database_does_not_empty_the_cache(db, monkeypatch):
    _damage_cache(db)
    dbhealth.check()

    def locked(conn, *, copy_rows):
        assert copy_rows, "the cache must not be rebuilt empty"
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(dbhealth, "_rebuild_cache", locked)
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        dbhealth.repair_json_cache()
    assert dbhealth.status()["repaired"] == []


def test_snapshots_are_pruned_to_the_setting(db):
    _old_snapshots("01", "02", "03")
    db.set_setting("db_snapshots_keep", "2")
    dbhealth.check()
    path = dbhealth.snapshot()
    assert _backups() == ["tracker-2000-01-03.db", os.path.basename(path)]


def test_no_pruning_after_a_failed_check(db):
    _old_snapshots("01", "02", "03")
    db.set_setting("db_snapshots_keep", "1")
    _damage_cache(db)
    dbhealth.check()
    with pytest.raises(dbhealth.SnapshotError):
        dbhealth.snapshot()
    assert len(_backups()) == 3
    assert dbhealth.status()["snapshot_error"]


def test_zero_turns_snapshots_off(db):
    db.set_setting("db_snapshots_keep", "0")
    assert dbhealth.snapshot() is None
    assert _backups() == []


def test_low_disk_space_skips_the_snapshot(db, monkeypatch):
    monkeypatch.setattr(dbhealth.shutil, "disk_usage",
                        lambda path: type("Usage", (), {"free": 1})())
    with pytest.raises(dbhealth.SnapshotError):
        dbhealth.snapshot()
    assert _backups() == []


def test_system_endpoint_reports_the_database(db, client):
    dbhealth.check()
    body = client.get("/api/system").get_json()["database_health"]
    assert body["ok"] is True
    assert body["damaged"] == [] and body["repaired"] == []
    assert body["backup_dir"] == dbhealth.backup_dir()
