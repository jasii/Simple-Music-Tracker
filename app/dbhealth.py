"""Database health: check it, repair the cache table, keep daily snapshots.

A damaged database used to go unnoticed until a page failed. It's checked at
startup and once a day; damage confined to ``json_cache`` (re-fetchable data
only) is repaired, and a dated copy is written next to the database so there
is something to go back to for the rest.
"""

import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from datetime import date, datetime

from . import db

_log = logging.getLogger(__name__)

DEFAULT_KEEP = 3
_SNAPSHOT_RE = re.compile(r"^tracker-\d{4}-\d{2}-\d{2}\.db$")
_DAMAGED_PREFIX = "tracker-damaged-"
_IMPORT_PREFIX = "tracker-before-import-"
_IMPORT_KEEP = 2
# Damage no table's own check owns up to (the free list, say).
_WHOLE_FILE = "database file"

# What the last check, repair and snapshot found, for /api/system.
_state = {}
_snapshot_lock = threading.Lock()


class SnapshotError(Exception):
    """No snapshot was written; the message says why."""


def reset():
    _state.update(checked_at=None, ok=None, damaged=[], repaired=[],
                  last_snapshot=None, snapshot_error=None)


reset()


def backup_dir():
    return os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), "backups")


def status():
    out = {k: list(v) if isinstance(v, list) else v for k, v in _state.items()}
    # After a restart the newest file on disk is still the last snapshot.
    if out["last_snapshot"] is None:
        names = _snapshots()
        if names:
            try:
                out["last_snapshot"] = os.path.getmtime(os.path.join(backup_dir(), names[-1]))
            except OSError:
                pass
    out["backup_dir"] = backup_dir()
    return out


def _passes(conn, pragma):
    try:
        return [r[0] for r in conn.execute(pragma).fetchall()] == ["ok"]
    except sqlite3.OperationalError:
        raise  # locked or unreadable for now: not evidence of damage
    except sqlite3.DatabaseError:
        return False


def _damaged_tables():
    try:
        conn = db.get_connection()
        try:
            if _passes(conn, "PRAGMA quick_check"):
                return []
            names = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()]
            damaged = []
            for name in names:
                quoted = name.replace("'", "''")
                if not _passes(conn, f"PRAGMA integrity_check('{quoted}')"):
                    damaged.append(name)
            return damaged or [_WHOLE_FILE]
        finally:
            conn.close()
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        return [_WHOLE_FILE]


def check():
    """Check the database; returns the names of the damaged tables."""
    damaged = _damaged_tables()
    _state.update(checked_at=time.time(), ok=not damaged, damaged=damaged)
    if damaged:
        _log.error("database is damaged: %s (snapshots are in %s)",
                   ", ".join(damaged), backup_dir())
    return damaged


def _copy(target):
    """Copy the live database to *target* through SQLite's backup API."""
    source = db.get_connection()
    try:
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            dest.close()
    finally:
        source.close()


def _keep_damaged_copy():
    folder = backup_dir()
    os.makedirs(folder, exist_ok=True)
    name = f"{_DAMAGED_PREFIX}{time.strftime('%Y%m%d-%H%M%S')}.db"
    path = os.path.join(folder, name)
    try:
        _copy(path)
    except sqlite3.Error:
        # Too damaged for the backup API: take the files as they are.
        shutil.copyfile(db.DB_PATH, path)
        if os.path.exists(db.DB_PATH + "-wal"):
            shutil.copyfile(db.DB_PATH + "-wal", path + "-wal")
    for other in os.listdir(folder):
        if other.startswith(_DAMAGED_PREFIX) and not other.startswith(name):
            os.remove(os.path.join(folder, other))
    return path


def _rebuild_cache(conn, *, copy_rows):
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DROP TABLE IF EXISTS json_cache_new")
        conn.execute(db.JSON_CACHE_DDL.replace("json_cache", "json_cache_new"))
        if copy_rows:
            # NOT INDEXED: the index is what can't be trusted. Oldest first,
            # so the newest of two rows with one key is the one that stays.
            conn.execute(
                "INSERT OR REPLACE INTO json_cache_new (cache_key, fetched_at, payload) "
                "SELECT cache_key, fetched_at, payload FROM json_cache NOT INDEXED "
                "ORDER BY fetched_at")
        conn.execute("DROP TABLE json_cache")
        conn.execute("ALTER TABLE json_cache_new RENAME TO json_cache")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _is_busy(exc):
    return any(word in str(exc) for word in ("locked", "busy"))


def repair_json_cache():
    """Rebuild ``json_cache`` when it's the only damaged table (see check)."""
    if _state["damaged"] != ["json_cache"]:
        return False
    path = _keep_damaged_copy()
    with db._write_lock:
        conn = db.get_connection()
        try:
            conn.isolation_level = None  # explicit transaction around the DDL
            try:
                _rebuild_cache(conn, copy_rows=True)
            except sqlite3.DatabaseError as exc:
                if isinstance(exc, sqlite3.OperationalError) and _is_busy(exc):
                    raise  # someone else has it for now: the rows are fine
                _log.warning("json_cache can't be read; starting it empty", exc_info=True)
                _rebuild_cache(conn, copy_rows=False)
            conn.execute("REINDEX json_cache")
        finally:
            conn.close()
    if check():
        return False
    _state["repaired"] = ["json_cache"]
    _log.warning("repaired json_cache; the damaged database was copied to %s", path)
    return True


def startup():
    """Check, and repair what can be repaired, before anything else runs."""
    if check():
        repair_json_cache()


def _keep():
    try:
        return max(int(db.get_setting("db_snapshots_keep")), 0)
    except (TypeError, ValueError, sqlite3.Error):
        return DEFAULT_KEEP


def _snapshots():
    """Dated snapshot file names, oldest first."""
    try:
        return sorted(n for n in os.listdir(backup_dir()) if _SNAPSHOT_RE.match(n))
    except OSError:
        return []


def _write_snapshot(name):
    folder = backup_dir()
    os.makedirs(folder, exist_ok=True)
    if shutil.disk_usage(folder).free < 2 * db.db_size_bytes():
        raise SnapshotError("not enough free disk space for a snapshot")
    path = os.path.join(folder, name)
    part = path + ".part"
    try:
        if os.path.exists(part):
            os.remove(part)
        _copy(part)
        conn = sqlite3.connect(part)
        try:
            if not _passes(conn, "PRAGMA integrity_check"):
                raise SnapshotError("the copy failed its integrity check")
        finally:
            conn.close()
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return path


def snapshot():
    """Write today's snapshot and prune old ones.

    Returns its path, or None when snapshots are turned off. Raises
    SnapshotError when one was wanted and couldn't be written.
    """
    keep = _keep()
    if not keep:
        _state["snapshot_error"] = None
        return None
    with _snapshot_lock:
        try:
            path = _write_snapshot(f"tracker-{date.today().isoformat()}.db")
        except (OSError, sqlite3.Error, SnapshotError) as exc:
            _state["snapshot_error"] = str(exc)
            _log.error("database snapshot failed: %s", exc)
            raise SnapshotError(str(exc)) from exc
        _state.update(last_snapshot=time.time(), snapshot_error=None)
        # With a damaged database the older snapshots are the good ones.
        if _state["ok"] is not False:
            for name in _snapshots()[:-keep]:
                os.remove(os.path.join(backup_dir(), name))
    return path


def snapshot_before_import():
    """Copy the database before a restore replaces it; the newest two are kept.

    Taken even when daily snapshots are off, under its own name so a second
    restore on the same day can't destroy the copy from before the first.
    Raises SnapshotError.
    """
    with _snapshot_lock:
        try:
            path = _write_snapshot(f"{_IMPORT_PREFIX}{datetime.now():%Y%m%d-%H%M%S-%f}.db")
            copies = sorted(n for n in os.listdir(backup_dir())
                            if n.startswith(_IMPORT_PREFIX) and n.endswith(".db"))
            for name in copies[:-_IMPORT_KEEP]:
                os.remove(os.path.join(backup_dir(), name))
        except (OSError, sqlite3.Error) as exc:
            raise SnapshotError(str(exc)) from exc
    return path
