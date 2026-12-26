"""Shared test setup.

Each test gets its own empty database (a temp file), and the app is imported
with SMT_NO_BACKGROUND=1 so no scheduler or warm-up thread starts. Both env
vars must be set before anything under app/ is imported.
"""
import ipaddress
import os
import socket
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["SMT_NO_BACKGROUND"] = "1"
os.environ.setdefault("SMT_DB_PATH", os.path.join(tempfile.mkdtemp(prefix="smt-boot-"), "boot.db"))
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
import requests  # noqa: E402


def _refuse(*args, **kwargs):
    raise requests.ConnectionError("tests may not use the network")


@pytest.fixture(autouse=True, scope="session")
def no_network():
    """Any real outgoing request raises. Never undone: a background thread
    still running after its test, or at exit, must not get out either."""
    requests.Session.send = _refuse
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError:
        pass
    else:
        cffi_requests.Session.request = _refuse
        cffi_requests.AsyncSession.request = _refuse

    connect = socket.create_connection

    def loopback_only(address, *args, **kwargs):
        host = address[0]
        try:
            local = host == "localhost" or ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = False
        if not local:
            raise OSError("tests may not use the network")
        return connect(address, *args, **kwargs)

    socket.create_connection = loopback_only


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    """A fresh, initialised database for every test."""
    from app import db as dbmod

    path = str(tmp_path / "tracker.db")
    # Switch to WAL before the app can see the file: the switch fails at once
    # when a thread left over from the last test has it open.
    fresh = sqlite3.connect(path)
    fresh.execute("PRAGMA journal_mode = WAL")
    fresh.close()
    monkeypatch.setattr(dbmod, "DB_PATH", path)
    dbmod.invalidate_settings_cache()
    dbmod._joint_cache.update(at=0.0, map={})
    dbmod.init_db()
    # An empty database is a new install waiting for the setup wizard, which
    # locks the API; most tests want an app that's already set up and open.
    # Tests of first-run setup clear this again.
    dbmod.set_setting("setup_complete", "true")
    from app import auth

    auth.invalidate()
    auth.limiter.reset()
    monkeypatch.delenv("SMT_AUTH_MODE", raising=False)
    monkeypatch.delenv("SMT_AUTH_TOKEN", raising=False)
    yield dbmod
    dbmod.invalidate_settings_cache()


@pytest.fixture()
def client():
    from app.main import app

    app.config["TESTING"] = True
    return app.test_client()


@pytest.fixture()
def make_artist(db):
    """make_artist(name, subscription="subscribed", track_count=10) -> id"""

    def make(name, subscription="subscribed", track_count=10, monitor_types="album,ep", mbid=None):
        conn = db.get_connection()
        try:
            cur = conn.execute(
                "INSERT INTO artists (name, sort_name, subscription, track_count, monitor_types, mbid) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (name, name.lower(), subscription, track_count, monitor_types, mbid),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    return make


@pytest.fixture()
def make_release(db):
    """make_release(artist_id, title, release_date, mbid=None, primary_type="Album") -> id"""

    def make(artist_id, title, release_date, mbid=None, primary_type="Album"):
        conn = db.get_connection()
        try:
            cur = conn.execute(
                "INSERT INTO releases (artist_id, title, release_date, mbid, primary_type) "
                "VALUES (?, ?, ?, ?, ?)",
                (artist_id, title, release_date, mbid, primary_type),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    return make
