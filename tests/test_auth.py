"""Accounts, sessions, API tokens, guessing limits and sign-in modes."""
import io
import json
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import access, auth

PW = "correct horse battery"


@pytest.fixture()
def owner(db, client):
    """An account with a password, in password mode."""
    uid = auth.create_user("joseph", PW)
    db.set_setting("auth_mode", "local")
    return uid


def _login(client, username="joseph", password=PW, **extra):
    return client.post("/api/auth/login", json={"username": username, "password": password, **extra})


def _confirm(client):
    assert client.post("/api/auth/confirm", json={"password": PW}).status_code == 200


def _cookie(client):
    found = client.get_cookie(auth.COOKIE)
    return found.value if found else None


def test_login_cookie_is_not_stored(client, db, owner):
    assert client.get("/api/nav").status_code == 401
    assert _login(client).status_code == 200
    raw = _cookie(client)
    assert raw
    conn = db.get_connection()
    try:
        stored = [r[0] for r in conn.execute("SELECT token_hash FROM sessions")]
    finally:
        conn.close()
    assert stored and raw not in stored
    assert client.get("/api/nav").status_code == 200
    state = client.get("/api/auth/state").get_json()
    assert state["signed_in"] and state["username"] == "joseph" and state["method"] == "password"


def test_wrong_password_and_unknown_user_look_the_same(client, owner):
    a = _login(client, password="not the password")
    b = _login(client, username="nobody")
    assert a.status_code == b.status_code == 401
    assert a.get_json() == b.get_json()


def test_sixth_failure_is_rate_limited(client, owner):
    for _ in range(5):
        assert _login(client, password="wrong wrong wrong").status_code == 401
    resp = _login(client, password="wrong wrong wrong")
    assert resp.status_code == 429 and int(resp.headers["Retry-After"]) >= 1
    # The right password waits too, until the wait is over.
    assert _login(client).status_code == 429


def test_expired_and_deleted_sessions_are_refused(client, db, owner, monkeypatch):
    _login(client, remember=False)
    assert client.get("/api/nav").status_code == 200
    real = auth._now
    monkeypatch.setattr(auth, "_now", lambda: real() + auth.SHORT_IDLE + 5)
    assert client.get("/api/nav").status_code == 401
    monkeypatch.setattr(auth, "_now", real)
    _login(client)
    sid = auth.list_sessions(owner)[0]["id"]
    auth.delete_session(sid)
    assert client.get("/api/nav").status_code == 401


def test_password_change_ends_other_sessions(client, owner):
    from app.main import app

    other = app.test_client()
    _login(other)
    _login(client)
    resp = client.post("/api/auth/password", json={"current": PW, "new": "a brand new password"})
    assert resp.status_code == 200 and resp.get_json()["ended"] == 1
    assert client.get("/api/nav").status_code == 200
    assert other.get("/api/nav").status_code == 401
    assert client.post("/api/auth/password", json={"current": "wrong", "new": "x" * 12}).status_code == 403


def test_bearer_tokens(client, owner, monkeypatch):
    monkeypatch.setenv("SMT_AUTH_TOKEN", "env-token-value")
    assert client.get("/api/nav", headers={"Authorization": "Bearer env-token-value"}).status_code == 200
    _login(client)
    _confirm(client)
    made = client.post("/api/auth/tokens", json={"name": "script"}).get_json()
    client.post("/api/auth/logout")
    header = {"Authorization": "Bearer " + made["token"]}
    assert client.get("/api/nav", headers=header).status_code == 200
    # A token is not a person: it can't manage sign-in.
    assert client.get("/api/auth/sessions", headers=header).status_code == 401
    _login(client)
    client.delete(f"/api/auth/tokens/{made['id']}")
    client.post("/api/auth/logout")
    assert client.get("/api/nav", headers=header).status_code == 401


def test_mode_none_is_open(client, db):
    assert auth.mode() == "none"
    assert client.get("/api/nav").status_code == 200
    assert client.get("/api/auth/state").get_json()["signed_in"] is True


def test_existing_install_stays_open(tmp_path, monkeypatch, client):
    from app import db as dbmod

    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "old.db"))
    dbmod.invalidate_settings_cache()
    conn = dbmod.get_connection()
    try:
        conn.executescript(dbmod.SCHEMA)
        conn.execute("INSERT INTO artists (name, sort_name) VALUES ('Clinic', 'clinic')")
        conn.commit()
    finally:
        conn.close()
    dbmod.init_db()
    auth.invalidate()
    assert dbmod.get_setting("setup_complete") == "true"
    assert auth.mode() == "none"
    assert client.get("/api/nav").status_code == 200


def test_legacy_token_setting_migrates(tmp_path, monkeypatch, client):
    from app import db as dbmod

    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "old.db"))
    dbmod.invalidate_settings_cache()
    conn = dbmod.get_connection()
    try:
        conn.executescript(dbmod.SCHEMA)
        conn.execute("INSERT INTO settings (key, value) VALUES ('auth_token', 'old-secret')")
        conn.commit()
    finally:
        conn.close()
    dbmod.init_db()
    auth.invalidate()
    assert dbmod.get_setting("auth_token") in (None, "")
    assert auth.mode() == "token"
    assert client.get("/api/nav").status_code == 401
    assert client.get("/api/nav", headers={"Authorization": "Bearer old-secret"}).status_code == 200
    assert client.post("/api/auth/login", json={"token": "old-secret"}).status_code == 200
    # Now make a real account from that session.
    resp = client.post("/api/auth/account", json={"username": "joseph", "password": PW})
    assert resp.status_code == 200
    assert auth.mode() == "local" and auth.user_count() == 1
    client.post("/api/auth/logout")
    assert _login(client).status_code == 200


def test_account_on_open_install(client, db):
    resp = client.post("/api/auth/account", json={"username": "joseph", "password": "short"})
    assert resp.status_code == 400
    resp = client.post("/api/auth/account", json={"username": "joseph", "password": PW})
    assert resp.status_code == 200 and auth.mode() == "local"
    assert client.post("/api/auth/account", json={"username": "x", "password": PW}).status_code == 409


def test_forwarded_headers_ignored_without_trusted_proxy(client):
    resp = client.post("/api/settings", json={}, headers={
        "Origin": "http://evil.example", "X-Forwarded-Host": "evil.example"})
    assert resp.status_code == 403


def test_sign_in_settings_are_protected(client, db, owner):
    _login(client)
    client.post("/api/settings", json={"auth_mode": "none", "setup_complete": "", "oidc_issuer": "x"})
    db.invalidate_settings_cache()
    assert db.get_setting("auth_mode") == "local"
    assert db.get_setting("setup_complete") == "true"


def test_backup_carries_no_sign_in(client, db, owner):
    _login(client)
    _confirm(client)
    client.post("/api/auth/tokens", json={"name": "script"})
    resp = client.get("/api/backup")
    z = zipfile.ZipFile(io.BytesIO(resp.data))
    blob = b"".join(z.read(n) for n in z.namelist())
    assert b"scrypt" not in blob and b"token_hash" not in blob
    settings = json.loads(z.read("settings.json"))
    assert not [k for k in settings if auth.is_protected(k)]
    # A backup that does carry them doesn't restore them.
    db.import_settings({"auth_mode": "none", "setup_complete": ""})
    assert db.get_setting("auth_mode") == "local"


def test_mode_change_rules(client, db, owner):
    _login(client)
    _confirm(client)
    assert client.post("/api/auth/mode", json={"mode": "oidc"}).status_code == 400
    assert client.post("/api/auth/mode", json={"mode": "bogus"}).status_code == 400
    assert client.post("/api/auth/mode", json={"mode": "none"}).status_code == 200
    assert client.get("/api/nav").status_code == 200


def test_env_mode_wins(client, db, owner, monkeypatch):
    monkeypatch.setenv("SMT_AUTH_MODE", "none")
    assert client.get("/api/nav").status_code == 200
    assert client.post("/api/auth/mode", json={"mode": "local"}).status_code == 409


def test_purge_expired(db, owner, monkeypatch):
    auth.create_session(owner, "password", remember=False)
    auth.create_session(owner, "password", remember=True)
    real = auth._now
    monkeypatch.setattr(auth, "_now", lambda: real() + auth.SHORT_IDLE + 5)
    assert auth.purge_expired() == 1


def test_security_headers(client):
    resp = client.get("/api/health")
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Referrer-Policy"] == "same-origin"
    assert client.get("/api/auth/state").headers["Cache-Control"] == "no-store"


def test_safe_next_refuses_other_sites():
    from app.access import safe_next

    for bad in ("//evil.example", "/\\evil.example", "/\t/evil.example", "https://evil.example", None):
        assert safe_next(bad) == "/"
    assert safe_next("/artists?q=x") == "/artists?q=x"


# --- guessing limits ----------------------------------------------------------

ADDRESS_A = {"REMOTE_ADDR": "203.0.113.5"}
ADDRESS_B = {"REMOTE_ADDR": "198.51.100.7"}


@pytest.fixture()
def clock(monkeypatch):
    """auth._now() that only moves when the test says so."""
    now = [auth._now()]
    monkeypatch.setattr(auth, "_now", lambda: now[0])
    return now


def test_old_failures_decay(clock):
    for _ in range(4):
        assert auth.limiter.attempt("ip:x") == 0
    clock[0] += 2 * auth.MAX_WAIT  # 4 halves twice, to 1
    for _ in range(4):
        assert auth.limiter.attempt("ip:x") == 0
    assert auth.limiter.attempt("ip:x") > 0


def test_parallel_attempts_cannot_all_pass(clock):
    start = threading.Barrier(20)

    def go(_):
        start.wait()
        return auth.limiter.attempt("ip:x")

    with ThreadPoolExecutor(max_workers=20) as pool:
        waits = list(pool.map(go, range(20)))
    assert waits.count(0) == auth.FREE_FAILURES


def test_lockout_from_one_address_leaves_the_owner_in(client, owner, clock):
    for _ in range(5):
        resp = client.post("/api/auth/login", environ_base=ADDRESS_A,
                           json={"username": "joseph", "password": "wrong wrong wrong"})
        assert resp.status_code == 401
    for address, status in ((ADDRESS_A, 429), (ADDRESS_B, 200)):
        resp = client.post("/api/auth/login", environ_base=address,
                           json={"username": "joseph", "password": PW})
        assert resp.status_code == status


def test_guesses_from_many_addresses_slow_the_name_briefly(clock):
    waits = []
    for n in range(200):
        wait = auth.limiter.attempt(*auth.login_keys(f"192.0.2.{n}", "Joseph"))
        waits.append(wait)
        clock[0] += wait  # each guesser sits out the wait, then moves on
    assert waits[:50] == [0] * 50
    assert 0 < max(waits) <= auth.USER_MAX_WAIT + 1


def test_valid_token_passes_while_the_address_is_limited(client, owner, clock, monkeypatch):
    monkeypatch.setenv("SMT_AUTH_TOKEN", "env-token-value")
    bad = {"Authorization": "Bearer nonsense"}
    for _ in range(5):
        assert client.get("/api/nav", headers=bad).status_code == 401
    resp = client.get("/api/nav", headers=bad)
    assert resp.status_code == 429 and int(resp.headers["Retry-After"]) >= 1
    # Short enough to guess, so it waits like the rest; a long one doesn't.
    short = {"Authorization": "Bearer env-token-value"}
    assert client.get("/api/nav", headers=short).status_code == 429
    monkeypatch.setenv("SMT_AUTH_TOKEN", "k" * 40)
    assert client.get("/api/nav", headers={"Authorization": "Bearer " + "k" * 40}).status_code == 200


def test_unbelieved_forwarded_for_is_warned_about_once(client, owner, monkeypatch, caplog):
    monkeypatch.delenv("SMT_TRUSTED_PROXIES", raising=False)
    monkeypatch.setattr(access, "_warned_shared_address", False)
    for _ in range(2):
        client.post("/api/auth/login", headers={"X-Forwarded-For": "203.0.113.9"},
                    json={"username": "joseph", "password": PW})
    assert sum("SMT_TRUSTED_PROXIES" in r.getMessage() for r in caplog.records) == 1
