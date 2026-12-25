"""The one app address, the password check and the settings that went."""
import io
import json
import zipfile

import pytest

from app import auth, digest, secrets_policy

PW = "correct horse battery"


def _raw(db, key):
    conn = db.get_connection()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    return row["value"] if row else None


@pytest.mark.parametrize("base, old, want", [
    ("", "", ""),
    ("", "https://old.example", "https://old.example"),
    ("https://new.example", "", "https://new.example"),
    ("https://new.example", "https://old.example", "https://new.example"),
])
def test_address_migration(db, base, old, want):
    db.set_settings({"base_url": base, "app_base_url": old, "home_page": "missing"})
    db.init_db()
    assert db.get_setting("base_url") == want
    assert digest.base_url() == want
    assert _raw(db, "app_base_url") is None and _raw(db, "home_page") is None


def test_old_name_is_accepted(client, db):
    client.post("/api/settings", json={"app_base_url": "https://music.example.com/smt/"})
    assert db.get_setting("base_url") == "https://music.example.com/smt"
    db.import_settings({"app_base_url": "http://nas:8080", "base_url": "", "home_page": "missing"})
    assert db.get_setting("base_url") == "http://nas:8080"
    assert _raw(db, "app_base_url") is None and _raw(db, "home_page") is None
    db.import_settings({"app_base_url": ""})
    assert db.get_setting("base_url") == "http://nas:8080"


@pytest.mark.parametrize("bad", ["music.example.com", "ftp://x", "http://", "http://h:abc",
                                 "https://a b", "https://u@h", "https://h/?q=1"])
def test_bad_address_is_refused(client, db, bad):
    resp = client.post("/api/settings", json={"base_url": bad, "default_theme": "light"}).get_json()
    assert "base_url" in resp["errors"]
    assert db.get_setting("base_url") == ""
    assert db.get_setting("default_theme") == "light"


def test_calendar_uses_the_address(client, db):
    assert client.get("/api/calendar").get_json()["url"].startswith("http://localhost/calendar/")
    db.set_setting("base_url", "https://music.example.com")
    assert client.get("/api/calendar").get_json()["url"].startswith("https://music.example.com/calendar/")


# --- password confirmation ---------------------------------------------------

@pytest.fixture()
def signed_in(db, client):
    auth.create_user("joseph", PW)
    db.set_setting("auth_mode", "local")
    assert client.post("/api/auth/login", json={"username": "joseph", "password": PW}).status_code == 200


ACTIONS = {
    "off": lambda c, **kw: c.post("/api/auth/mode", json={"mode": "none"}, **kw),
    "password": lambda c, **kw: c.post("/api/auth/password", json={"new": "another long password"}, **kw),
    "token": lambda c, **kw: c.post("/api/auth/tokens", json={"name": "x"}, **kw),
    "backup": lambda c, **kw: c.get("/api/backup?sections=settings", **kw),
}


@pytest.mark.parametrize("name", ACTIONS)
def test_action_needs_confirmation(client, signed_in, monkeypatch, name):
    act = ACTIONS[name]
    resp = act(client)
    assert resp.status_code == 403 and resp.get_json() == {"error": "confirm_password"}
    assert client.post("/api/auth/confirm", json={"password": PW}).status_code == 200
    real = auth._now
    monkeypatch.setattr(auth, "_now", lambda: real() + auth.CONFIRM_FOR + 1)
    assert act(client).status_code == 403
    monkeypatch.setattr(auth, "_now", real)
    assert act(client).status_code == 200


@pytest.mark.parametrize("name", ACTIONS)
def test_bearer_token_is_refused(client, signed_in, name):
    _tid, raw = auth.create_token("script")
    client.post("/api/auth/logout")
    resp = ACTIONS[name](client, headers={"Authorization": "Bearer " + raw})
    assert resp.status_code in (401, 403)


def test_wrong_confirmation(client, signed_in):
    assert client.post("/api/auth/confirm", json={"password": "nope"}).status_code == 403
    assert client.get("/api/backup").status_code == 403
    for _ in range(5):
        client.post("/api/auth/confirm", json={"password": "nope"})
    assert client.post("/api/auth/confirm", json={"password": PW}).status_code == 429


def test_sso_only_account_is_not_asked(client, db):
    uid = auth.create_user("joseph")
    db.set_setting("auth_mode", "oidc")
    client.set_cookie(auth.COOKIE, auth.create_session(uid, "oidc"))
    assert client.get("/api/backup?check=1").status_code == 200
    assert client.post("/api/auth/tokens", json={"name": "x"}).status_code == 200


def test_backup_without_secrets(client, db, signed_in):
    secret = secrets_policy.secret_keys()
    db.set_settings({key: "s3cret-value" for key in secret if not auth.is_protected(key)})
    assert client.get("/api/backup?sections=artists,lists&check=1").status_code == 200
    resp = client.get("/api/backup?secrets=0")
    assert resp.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(resp.data))
    assert not set(json.loads(z.read("settings.json"))) & secret
    assert b"s3cret-value" not in b"".join(z.read(n) for n in z.namelist())
