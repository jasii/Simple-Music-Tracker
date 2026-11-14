"""Single sign-on with OpenID Connect (Authentik, Authelia, Pocket ID,
Keycloak, ...).

The authorization code flow with PKCE, ``state`` and ``nonce``. Those three
values ride in a short-lived signed cookie scoped to ``/auth/oidc``, so
nothing is stored on the server before sign-in. The ID token is checked with
joserfc (the JOSE library from the Authlib project): its signature against
the provider's published keys, asymmetric algorithms only, and its issuer,
audience, expiry and nonce.

Who gets in is the account whose stored ``(issuer, subject)`` pair matches
the token. The pair is stored by connecting SSO from a signed-in session (or
by the setup wizard on a new install); an email address is never used to
match, because providers let people change theirs.

The provider is usually on the home network, so its address is not passed
through netguard (which refuses private hosts). Only the signed-in owner can
set it, and plain http is accepted only for a private address.
"""

import base64
import hashlib
import hmac
import logging
import secrets
import threading
import time
from urllib.parse import urlencode, urlsplit

import requests
from itsdangerous import BadSignature, URLSafeTimedSerializer
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from . import auth, db, netguard

log = logging.getLogger("app.oidc")

FLOW_COOKIE = "smt_oidc"
FLOW_PATH = "/auth/oidc"
FLOW_SECONDS = 600
DISCOVERY_SECONDS = 3600
TIMEOUT = 10
# Asymmetric only: an HMAC algorithm would let anyone holding the client
# secret (or confusing a public key for one) mint tokens.
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"]
DEFAULT_SCOPES = "openid profile email"
DEFAULT_LABEL = "Sign in with SSO"

_cache = {}
_lock = threading.Lock()


class OidcError(Exception):
    """Something about the provider or the sign-in didn't check out."""


# --- settings ------------------------------------------------------------------

def config():
    return {
        "issuer": (db.get_setting("oidc_issuer") or "").strip().rstrip("/"),
        "client_id": (db.get_setting("oidc_client_id") or "").strip(),
        "client_secret": db.get_setting("oidc_client_secret") or "",
        "scopes": (db.get_setting("oidc_scopes") or "").strip() or DEFAULT_SCOPES,
        "label": (db.get_setting("oidc_label") or "").strip() or DEFAULT_LABEL,
    }


def configured():
    c = config()
    return bool(c["issuer"] and c["client_id"])


def save_config(values):
    """Store provider settings (a blank secret keeps the stored one)."""
    issuer = (values.get("issuer") or "").strip().rstrip("/")
    if issuer:
        check_issuer_url(issuer)
    for key in ("issuer", "client_id", "scopes", "label"):
        if key in values:
            value = (values.get(key) or "").strip()
            db.set_setting("oidc_" + key, value.rstrip("/") if key == "issuer" else value)
    secret = values.get("client_secret")
    if secret == "__clear__":
        db.set_setting("oidc_client_secret", "")
    elif secret:
        db.set_setting("oidc_client_secret", secret.strip())
    with _lock:
        _cache.clear()


def check_issuer_url(url):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise OidcError("The issuer must be an http(s) address.")
    if parts.scheme == "http":
        try:
            netguard.check(url)
        except netguard.Blocked:
            return  # private or local: plain http is the owner's call
        raise OidcError("Use https for a provider on the internet.")


def public_state():
    c = config()
    on = configured()
    logout = None
    if on:
        cached = _cache.get(c["issuer"])
        if cached:
            logout = cached[1].get("end_session_endpoint")
    return {
        "configured": on,
        "enabled": on and auth.oidc_allowed(),
        "label": c["label"],
        "logout_url": logout,
    }


# --- provider metadata ---------------------------------------------------------

def _get_json(url):
    resp = requests.get(url, timeout=TIMEOUT, headers={"Accept": "application/json"})
    resp.raise_for_status()
    return resp.json()


def _post_form(url, data, auth_pair=None):
    resp = requests.post(url, data=data, auth=auth_pair, timeout=TIMEOUT,
                         headers={"Accept": "application/json"})
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code >= 400:
        raise OidcError(f"token endpoint said {resp.status_code}: "
                        f"{body.get('error_description') or body.get('error') or 'no detail'}")
    return body


def discovery(force=False):
    """The provider's metadata, cached for an hour."""
    issuer = config()["issuer"]
    if not issuer:
        raise OidcError("No issuer set.")
    with _lock:
        cached = _cache.get(issuer)
    if cached and not force and time.time() - cached[0] < DISCOVERY_SECONDS:
        return cached[1]
    try:
        doc = _get_json(issuer + "/.well-known/openid-configuration")
    except (requests.RequestException, ValueError) as exc:
        raise OidcError(f"Couldn't read {issuer}/.well-known/openid-configuration: {exc}") from exc
    if (doc.get("issuer") or "").rstrip("/") != issuer:
        raise OidcError(f"The provider calls itself {doc.get('issuer')!r}, not {issuer!r}. "
                        "Use exactly the issuer it publishes.")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not doc.get(key):
            raise OidcError(f"The provider's metadata has no {key}.")
    with _lock:
        _cache[issuer] = (time.time(), doc)
        _cache.pop(("jwks", issuer), None)
    return doc


def _keys(doc, force=False):
    key = ("jwks", doc["issuer"])
    with _lock:
        cached = _cache.get(key)
    if cached and not force:
        return cached
    try:
        keys = KeySet.import_key_set(_get_json(doc["jwks_uri"]))
    except (requests.RequestException, ValueError, JoseError) as exc:
        raise OidcError(f"Couldn't read the provider's signing keys: {exc}") from exc
    with _lock:
        _cache[key] = keys
    return keys


def test():
    """What the provider publishes, for the settings page's Test button."""
    doc = discovery(force=True)
    keys = _keys(doc, force=True)
    return {
        "issuer": doc["issuer"],
        "keys": len(keys.keys),
        "pkce": "S256" in (doc.get("code_challenge_methods_supported") or ["S256"]),
        "logout": bool(doc.get("end_session_endpoint")),
    }


# --- the flow ------------------------------------------------------------------

def _serializer():
    secret = db.get_setting("auth_flow_secret") or ""
    if not secret:
        secret = secrets.token_hex(32)
        db.set_setting("auth_flow_secret", secret)
    return URLSafeTimedSerializer(secret, salt="smt-oidc-flow")


def redirect_uri(request_root):
    base = (db.get_setting("base_url") or "").strip().rstrip("/") or request_root.rstrip("/")
    return base + FLOW_PATH + "/callback"


def start(request_root, purpose, next_path="/", user_id=None, ticket=None):
    """Return (authorization URL, flow cookie value)."""
    c = config()
    doc = discovery()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    flow = {
        "state": secrets.token_urlsafe(24),
        "nonce": secrets.token_urlsafe(24),
        "verifier": verifier,
        "next": next_path,
        "purpose": purpose,
        "uid": user_id,
        "ticket": ticket,
        "redirect_uri": redirect_uri(request_root),
    }
    params = {
        "response_type": "code",
        "client_id": c["client_id"],
        "redirect_uri": flow["redirect_uri"],
        "scope": c["scopes"] if "openid" in c["scopes"].split() else "openid " + c["scopes"],
        "state": flow["state"],
        "nonce": flow["nonce"],
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    sep = "&" if "?" in doc["authorization_endpoint"] else "?"
    return doc["authorization_endpoint"] + sep + urlencode(params), _serializer().dumps(flow)


def read_flow(value):
    try:
        return _serializer().loads(value or "", max_age=FLOW_SECONDS)
    except BadSignature:
        return None


def finish(flow, args):
    """Check the provider's answer; return the ID token's claims."""
    if args.get("error"):
        raise OidcError(f"the provider said {args.get('error')}: {args.get('error_description') or ''}".strip())
    if not flow or not hmac.compare_digest(str(args.get("state") or ""), flow["state"]):
        raise OidcError("state mismatch (an old or forged sign-in link)")
    code = args.get("code")
    if not code:
        raise OidcError("no code in the answer")
    c = config()
    doc = discovery()
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": flow["redirect_uri"],
        "code_verifier": flow["verifier"],
    }
    methods = doc.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
    pair = None
    if c["client_secret"] and "client_secret_basic" in methods:
        pair = (c["client_id"], c["client_secret"])
    else:
        data["client_id"] = c["client_id"]
        if c["client_secret"]:
            data["client_secret"] = c["client_secret"]
    try:
        tokens = _post_form(doc["token_endpoint"], data, pair)
    except requests.RequestException as exc:
        raise OidcError(f"couldn't reach the token endpoint: {exc}") from exc
    id_token = tokens.get("id_token")
    if not id_token:
        raise OidcError("the provider sent no ID token (is the openid scope allowed?)")
    return verify_id_token(id_token, doc, c["client_id"], flow["nonce"])


def verify_id_token(id_token, doc, client_id, nonce):
    keys = _keys(doc)
    try:
        token = jwt.decode(id_token, keys, algorithms=ALGORITHMS)
    except JoseError:
        # A key the cached set doesn't have: the provider may have rotated.
        keys = _keys(doc, force=True)
        try:
            token = jwt.decode(id_token, keys, algorithms=ALGORITHMS)
        except (JoseError, ValueError) as exc:
            raise OidcError(f"ID token signature didn't check out: {exc}") from exc
    except ValueError as exc:
        raise OidcError(f"ID token unreadable: {exc}") from exc
    claims = token.claims
    registry = jwt.JWTClaimsRegistry(
        leeway=60,
        iss={"essential": True, "value": doc["issuer"]},
        sub={"essential": True},
        exp={"essential": True},
        iat={"essential": True},
        nonce={"essential": True, "value": nonce},
    )
    try:
        registry.validate(claims)
    except JoseError as exc:
        raise OidcError(f"ID token refused: {exc}") from exc
    aud = claims.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if client_id not in audiences:
        raise OidcError("ID token is for another client")
    if len(audiences) > 1 and claims.get("azp") != client_id:
        raise OidcError("ID token's azp is not this client")
    return claims


def username_from(claims):
    for key in ("preferred_username", "nickname", "name"):
        name = auth.check_username(claims.get(key))
        if name:
            return name
    email = claims.get("email") or ""
    return auth.check_username(email.split("@")[0]) or "owner"
