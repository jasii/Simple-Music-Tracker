"""First-run setup: the API is locked until the owner, holding the setup
code, makes an account (or chooses no login)."""
import os

import pytest

from app import auth, setup

PW = "correct horse battery"


@pytest.fixture()
def fresh(db, monkeypatch):
    """A new install: never set up, no account."""
    monkeypatch.delenv("SMT_SETUP_CODE", raising=False)
    db.set_setting("setup_complete", "")
    setup.forget_code()
    auth.invalidate()
    assert auth.mode() == "setup"
    setup.announce()
    yield db
    setup.forget_code()


def _code():
    with open(setup.code_path(), encoding="utf-8") as fh:
        return fh.read().strip()


def test_new_install_is_locked(client, fresh):
    for path in ("/api/nav", "/api/settings", "/api/artists", "/api/backup"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/settings", json={"x": 1}).status_code == 401
    state = client.get("/api/auth/state").get_json()
    assert state["needs_setup"] is True and state["signed_in"] is False
    assert client.get("/api/setup/state").get_json()["new_install"] is True
    # The code went to a file only the app's user can read.
    assert oct(os.stat(setup.code_path()).st_mode & 0o777) == "0o600"


def test_account_needs_the_code(client, fresh):
    bad = client.post("/api/setup/account", json={"code": "AAAA-AAAA", "username": "joseph", "password": PW})
    assert bad.status_code == 403
    assert auth.user_count() == 0
    code = _code()
    # Dashes, case and spaces don't matter.
    ok = client.post("/api/setup/account", json={"code": code.lower().replace("-", " "), "username": "joseph", "password": PW})
    assert ok.status_code == 200
    assert not os.path.exists(setup.code_path())
    assert auth.mode() == "local"
    assert client.get("/api/nav").status_code == 200
    state = client.get("/api/auth/state").get_json()
    assert state["setup_pending"] is True and state["username"] == "joseph"
    again = client.post("/api/setup/account", json={"code": code, "username": "x", "password": PW})
    assert again.status_code == 409


def test_setup_code_is_rate_limited(client, fresh):
    for _ in range(5):
        assert client.post("/api/setup/code", json={"code": "WRONGONE"}).status_code == 403
    assert client.post("/api/setup/code", json={"code": _code()}).status_code == 429


def test_preset_code(client, fresh, monkeypatch):
    monkeypatch.setenv("SMT_SETUP_CODE", "my-own-code")
    setup.forget_code()
    assert client.post("/api/setup/code", json={"code": "MYOWNCODE"}).status_code == 200


def test_no_login_choice(client, fresh):
    resp = client.post("/api/setup/skip-login", json={"code": _code()})
    assert resp.status_code == 200
    assert auth.mode() == "none" and not auth.needs_setup()
    assert client.get("/api/nav").status_code == 200
    state = client.get("/api/auth/state").get_json()
    assert state["mode_chosen"] is True and state["setup_pending"] is True


def test_steps_resume_and_finish(client, fresh):
    client.post("/api/setup/account", json={"code": _code(), "username": "joseph", "password": PW})
    assert client.get("/api/setup/state").get_json()["step"] == "library"
    assert client.post("/api/setup/step", json={"step": "extras"}).status_code == 200
    assert client.get("/api/setup/state").get_json()["step"] == "extras"
    assert client.post("/api/setup/step", json={"step": "bogus"}).status_code == 400
    client.post("/api/setup/finish")
    assert client.get("/api/auth/state").get_json()["setup_pending"] is False
    client.post("/api/setup/restart")
    assert client.get("/api/setup/state").get_json()["step"] == "library"


def test_signed_out_cannot_drive_steps(client, fresh):
    client.post("/api/setup/account", json={"code": _code(), "username": "joseph", "password": PW})
    client.post("/api/auth/logout")
    assert client.post("/api/setup/finish").status_code == 401
