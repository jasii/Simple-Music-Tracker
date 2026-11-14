"""Single sign-on against a fake provider living in the test process."""
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from joserfc import jwt
from joserfc.jwk import KeySet, OctKey, RSAKey

from app import auth, oidc, setup

ISSUER = "https://id.example.test"
CLIENT = "smt-client"
PW = "correct horse battery"


class Provider:
    def __init__(self):
        self.key = RSAKey.generate_key(2048, parameters={"kid": "k1", "use": "sig"})
        self.claims = {}
        self.alg = "RS256"
        self.sign_key = self.key
        self.last_auth = None

    def doc(self):
        return {
            "issuer": ISSUER,
            "authorization_endpoint": ISSUER + "/authorize",
            "token_endpoint": ISSUER + "/token",
            "jwks_uri": ISSUER + "/jwks",
            "end_session_endpoint": ISSUER + "/logout",
            "code_challenge_methods_supported": ["S256"],
        }

    def get_json(self, url):
        if url.endswith("/.well-known/openid-configuration"):
            return self.doc()
        if url.endswith("/jwks"):
            return KeySet([self.key]).as_dict(private=False)
        raise AssertionError(url)

    def token(self, nonce, over):
        now = int(time.time())
        claims = {"iss": ISSUER, "sub": "user-1", "aud": CLIENT, "iat": now, "exp": now + 300,
                  "nonce": nonce, "preferred_username": "joseph", **self.claims, **over}
        claims = {k: v for k, v in claims.items() if v is not None}
        header = {"alg": self.alg, "kid": "k1"}
        return jwt.encode(header, claims, self.sign_key, algorithms=[self.alg])

    def post_form(self, url, data, auth_pair=None):
        assert url == ISSUER + "/token" and data["grant_type"] == "authorization_code"
        assert data["code_verifier"]
        self.last_auth = auth_pair
        return {"id_token": self.token(self.nonce, self.override)}


@pytest.fixture()
def provider(db, monkeypatch):
    p = Provider()
    p.override = {}
    monkeypatch.setattr(oidc, "_get_json", p.get_json)
    monkeypatch.setattr(oidc, "_post_form", p.post_form)
    oidc._cache.clear()
    db.set_setting("oidc_issuer", ISSUER)
    db.set_setting("oidc_client_id", CLIENT)
    db.set_setting("oidc_client_secret", "shh-but-long-enough-for-hmac-256")
    yield p
    oidc._cache.clear()


def _run(client, provider, start="/auth/oidc/start?next=/artists", state=None):
    resp = client.get(start)
    assert resp.status_code == 302, resp.data
    loc = urlsplit(resp.headers["Location"])
    if loc.netloc != "id.example.test":
        return resp
    q = parse_qs(loc.query)
    assert q["code_challenge_method"] == ["S256"] and q["code_challenge"][0]
    provider.nonce = q["nonce"][0]
    return client.get("/auth/oidc/callback", query_string={"code": "abc", "state": state or q["state"][0]})


@pytest.fixture()
def linked(db, provider):
    uid = auth.create_user("joseph", PW)
    auth.set_oidc_identity(uid, ISSUER, "user-1")
    db.set_setting("auth_mode", "local+oidc")
    return uid


def test_good_token_signs_in(client, provider, linked):
    resp = _run(client, provider)
    assert resp.headers["Location"] == "/artists"
    assert provider.last_auth == (CLIENT, "shh-but-long-enough-for-hmac-256")
    state = client.get("/api/auth/state").get_json()
    assert state["signed_in"] and state["method"] == "oidc"


@pytest.mark.parametrize("override", [
    {"nonce": "wrong"},
    {"aud": "someone-else"},
    {"iss": "https://evil.example"},
    {"exp": int(time.time()) - 3600},
    {"sub": "stranger"},
    {"aud": [CLIENT, "other"], "azp": "other"},
])
def test_bad_tokens_refused(client, provider, linked, override):
    provider.override = override
    resp = _run(client, provider)
    assert "/login?error=" in resp.headers["Location"]
    assert client.get("/api/nav").status_code == 401


def test_unsigned_and_hmac_tokens_refused(client, provider, linked, monkeypatch):
    # alg=none, and HS256 signed with something an attacker could know.
    for alg, key in (("none", None), ("HS256", OctKey.import_key("shh-but-long-enough-for-hmac-256"))):
        def forged(nonce, over, alg=alg, key=key):
            now = int(time.time())
            claims = {"iss": ISSUER, "sub": "user-1", "aud": CLIENT, "iat": now, "exp": now + 300, "nonce": nonce}
            if key is None:
                import base64
                import json

                enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
                return enc({"alg": "none"}) + "." + enc(claims) + "."
            return jwt.encode({"alg": alg}, claims, key, algorithms=[alg])

        monkeypatch.setattr(provider, "token", forged)
        resp = _run(client, provider)
        assert "/login?error=" in resp.headers["Location"], alg


def test_state_mismatch_and_missing_cookie(client, provider, linked):
    resp = _run(client, provider, state="forged")
    assert "error=sso_failed" in resp.headers["Location"]
    fresh = client.application.test_client()
    resp = fresh.get("/auth/oidc/callback", query_string={"code": "abc", "state": "x"})
    assert "error=sso_failed" in resp.headers["Location"]


def test_sso_off_in_password_mode(client, provider, linked, db):
    db.set_setting("auth_mode", "local")
    resp = client.get("/auth/oidc/start")
    assert "error=sso_off" in resp.headers["Location"]


def test_connect_from_signed_in_session(client, provider, db):
    auth.create_user("joseph", PW)
    db.set_setting("auth_mode", "local")
    client.post("/api/auth/login", json={"username": "joseph", "password": PW})
    resp = _run(client, provider, start="/auth/oidc/start?link=1")
    assert "sso=connected" in resp.headers["Location"]
    assert auth.user_by_oidc(ISSUER, "user-1")["username"] == "joseph"
    # SSO-only can't be switched on from a password session...
    assert client.post("/api/auth/mode", json={"mode": "oidc"}).status_code == 400
    assert client.post("/api/auth/mode", json={"mode": "local+oidc"}).status_code == 200
    # ...but can once signed in through SSO.
    client.post("/api/auth/logout")
    _run(client, provider)
    assert client.post("/api/auth/mode", json={"mode": "oidc"}).status_code == 200
    # And then the provider can't be swapped out, nor SSO disconnected.
    assert client.post("/api/auth/oidc", json={"issuer": "https://other.example"}).status_code == 409
    assert client.post("/api/auth/oidc/unlink").status_code == 409


def test_link_requires_session(client, provider, db):
    resp = client.get("/auth/oidc/start?link=1")
    assert resp.headers["Location"].startswith("/login")


def test_setup_by_sso_needs_code_and_ticket(client, provider, db, monkeypatch):
    monkeypatch.delenv("SMT_SETUP_CODE", raising=False)
    db.set_setting("setup_complete", "")
    setup.forget_code()
    auth.invalidate()
    code = setup.current_code()
    body = {"code": "WRONGWRONG", "issuer": ISSUER, "client_id": CLIENT}
    assert client.post("/api/setup/sso", json=body).status_code == 403
    # Without a ticket the flow isn't a setup, and plain SSO is off.
    assert "error=" in client.get("/auth/oidc/start").headers["Location"]
    started = client.post("/api/setup/sso", json={**body, "code": code}).get_json()
    resp = _run(client, provider, start=started["start"])
    assert resp.headers["Location"] == "/setup"
    assert auth.mode() == "oidc" and auth.user_by_oidc(ISSUER, "user-1")["username"] == "joseph"
    assert client.get("/api/nav").status_code == 200
    setup.forget_code()


def test_http_issuer_only_for_private_hosts():
    oidc.check_issuer_url("http://10.0.0.5:9000/application/o/smt")
    with pytest.raises(oidc.OidcError):
        oidc.check_issuer_url("http://93.184.216.34/")
