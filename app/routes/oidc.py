"""Single sign-on routes (app/oidc.py): the browser flow under /auth/oidc,
and the settings calls under /api/auth/oidc."""

from flask import Blueprint, g, jsonify, redirect, request

from .. import auth, db, oidc, secrets_policy, setup
from ..access import client_ip, safe_next, sign_in

bp = Blueprint("oidc", __name__)


def _json():
    return request.get_json(silent=True) or {}


def _flow_cookie(resp, value):
    resp.set_cookie(oidc.FLOW_COOKIE, value, max_age=oidc.FLOW_SECONDS, path=oidc.FLOW_PATH,
                    httponly=True, samesite="Lax", secure=request.is_secure)
    return resp


def _back(path, error=None):
    resp = redirect(path + (("&" if "?" in path else "?") + "error=" + error if error else ""))
    resp.delete_cookie(oidc.FLOW_COOKIE, path=oidc.FLOW_PATH)
    return resp


@bp.route("/auth/oidc/start")
def oidc_start():
    """Send the browser to the provider. ?link=1 connects SSO to the signed-in
    account; ?ticket= is the setup wizard's; otherwise it's a sign-in."""
    if not oidc.configured():
        return _back("/login", "sso_off")
    nxt = safe_next(request.args.get("next"))
    purpose, uid, ticket = "login", None, None
    if request.args.get("link"):
        if not g.get("session"):
            return _back("/login")
        purpose, uid, nxt = "link", g.session["user_id"], "/settings?tab=security"
    elif request.args.get("ticket"):
        ticket = request.args["ticket"]
        if not auth.needs_setup() or not setup.ticket_valid(ticket):
            return _back("/setup", "sso_failed")
        purpose, nxt = "setup", "/setup"
    elif not auth.oidc_allowed():
        return _back("/login", "sso_off")
    try:
        url, flow = oidc.start(request.url_root, purpose, nxt, uid, ticket)
    except oidc.OidcError as exc:
        oidc.log.warning("SSO start failed: %s", exc)
        return _back("/settings?tab=security" if purpose == "link" else "/login", "sso_failed")
    return _flow_cookie(redirect(url), flow)


@bp.route("/auth/oidc/callback")
def oidc_callback():
    flow = oidc.read_flow(request.cookies.get(oidc.FLOW_COOKIE))
    if not flow:
        oidc.log.warning("SSO callback without a valid flow cookie from %s", client_ip())
        return _back("/login", "sso_failed")
    failed = "/settings?tab=security" if flow["purpose"] == "link" else (
        "/setup" if flow["purpose"] == "setup" else "/login")
    try:
        claims = oidc.finish(flow, request.args)
    except oidc.OidcError as exc:
        oidc.log.warning("SSO sign-in refused from %s: %s", client_ip(), exc)
        return _back(failed, "sso_failed")
    issuer, subject = claims["iss"], str(claims["sub"])

    if flow["purpose"] == "link":
        session = g.get("session")
        if not session or session["user_id"] != flow["uid"]:
            return _back("/login")
        other = auth.user_by_oidc(issuer, subject)
        if other and other["id"] != session["user_id"]:
            return _back(failed, "sso_taken")
        auth.set_oidc_identity(session["user_id"], issuer, subject)
        oidc.log.info("SSO connected for %s", session["username"])
        return _back("/settings?tab=security&sso=connected")

    if flow["purpose"] == "setup":
        if not auth.needs_setup() or not setup.use_ticket(flow.get("ticket")):
            return _back("/setup", "sso_failed")
        try:
            uid = auth.create_user(oidc.username_from(claims), None, issuer, subject)
        except ValueError:
            return _back("/setup", "sso_failed")
        if not auth.env_mode():
            db.set_setting("auth_mode", "oidc")
        setup.set_step(setup.STEPS[0])
        setup.forget_code()
        return sign_in(_back("/setup"), auth.get_user(uid), "oidc")

    if not auth.oidc_allowed():
        return _back("/login", "sso_off")
    user = auth.user_by_oidc(issuer, subject)
    if not user:
        oidc.log.warning("SSO sign-in for an unknown subject %s from %s", subject, client_ip())
        return _back("/login", "sso_unknown")
    return sign_in(_back(safe_next(flow.get("next"))), user, "oidc")


def _may_configure():
    if g.get("session") or auth.mode() == "none":
        return None
    return jsonify({"error": "sign in first"}), 401


@bp.route("/api/auth/oidc", methods=["GET", "POST"])
def api_oidc_config():
    denied = _may_configure()
    if denied:
        return denied
    if request.method == "POST":
        data = _json()
        current = oidc.config()
        changes_provider = any(
            key in data and (data.get(key) or "").strip().rstrip("/") != current[key]
            for key in ("issuer", "client_id"))
        if changes_provider and auth.mode() == "oidc":
            return jsonify({"error": "Sign-in is single sign-on only. Allow passwords too before changing the provider."}), 409
        try:
            oidc.save_config(data)
        except oidc.OidcError as exc:
            return jsonify({"error": str(exc)}), 400
        oidc.log.info("SSO settings changed")
    c = oidc.config()
    session = g.get("session")
    user = auth.get_user(session["user_id"]) if session else None
    return jsonify({
        "issuer": c["issuer"],
        "client_id": c["client_id"],
        "client_secret": "",
        "client_secret__set": bool(c["client_secret"]),
        "scopes": c["scopes"],
        "label": c["label"],
        "redirect_uri": oidc.redirect_uri(request.url_root),
        "configured": oidc.configured(),
        "connected": bool(user and user.get("oidc_subject") and user.get("oidc_issuer") == c["issuer"]),
        "clear": secrets_policy.CLEAR,
    })


@bp.route("/api/auth/oidc/test", methods=["POST"])
def api_oidc_test():
    denied = _may_configure()
    if denied:
        return denied
    try:
        return jsonify({"ok": True, **oidc.test()})
    except oidc.OidcError as exc:
        return jsonify({"ok": False, "error": str(exc)})


@bp.route("/api/auth/oidc/unlink", methods=["POST"])
def api_oidc_unlink():
    session = g.get("session")
    if not session:
        return jsonify({"error": "sign in first"}), 401
    user = auth.get_user(session["user_id"])
    mode = auth.mode()
    if mode == "oidc" or (mode == "local+oidc" and not user.get("password_hash")):
        return jsonify({"error": "That would leave no way to sign in. Set a password and allow it first."}), 409
    auth.set_oidc_identity(user["id"], None, None)
    oidc.log.info("SSO disconnected for %s", user["username"])
    return jsonify({"ok": True})
