"""The setup wizard's routes (app/setup.py). Open without a session only
while the install is new (see access.py); the account and "No login"
calls also need the setup code."""

from flask import Blueprint, g, jsonify, request

from .. import auth, db, setup
from ..access import client_ip, sign_in

bp = Blueprint("setup", __name__)


def _json():
    return request.get_json(silent=True) or {}


def _code_ok():
    """None when the request carries the right setup code, else a response."""
    key = "setup:" + client_ip()
    wait = auth.limiter.wait(key)
    if wait:
        resp = jsonify({"error": f"Too many tries. Wait {wait} seconds.", "retry_after": wait})
        resp.status_code = 429
        resp.headers["Retry-After"] = str(wait)
        return resp
    if not setup.check_code(_json().get("code")):
        auth.limiter.fail(key)
        auth.log.warning("setup code refused from %s", client_ip())
        return jsonify({"error": "That setup code isn't right."}), 403
    auth.limiter.clear(key)
    return None


def _new_install():
    if not auth.needs_setup():
        return jsonify({"error": "This app is already set up."}), 409
    return None


def _may_continue():
    """Steps after the account: the owner (or anyone, with no login)."""
    if auth.mode() == "none" or g.get("session"):
        return None
    return jsonify({"error": "sign in first"}), 401


@bp.route("/api/setup/state")
def api_setup_state():
    new = auth.needs_setup()
    if new:
        setup.current_code()
    return jsonify({
        "new_install": new,
        "pending": new or setup.pending(),
        "step": "account" if new else setup.step(),
        "steps": list(setup.STEPS),
        "code_file": setup.code_path() if new else None,
        "password_min": auth.PASSWORD_MIN,
    })


@bp.route("/api/setup/code", methods=["POST"])
def api_setup_code():
    """Check the code before the account form, so a typo shows up early."""
    denied = _new_install() or _code_ok()
    return denied or jsonify({"ok": True})


@bp.route("/api/setup/account", methods=["POST"])
def api_setup_account():
    denied = _new_install() or _code_ok()
    if denied:
        return denied
    data = _json()
    try:
        uid = auth.create_user(data.get("username"), data.get("password"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not auth.env_mode():
        db.set_setting("auth_mode", "local")
    setup.set_step(setup.STEPS[0])
    setup.forget_code()
    return sign_in(jsonify({"ok": True}), auth.get_user(uid), "password")


@bp.route("/api/setup/skip-login", methods=["POST"])
def api_setup_skip_login():
    """"No login": a reverse proxy signs people in, or it stays on this machine."""
    denied = _new_install() or _code_ok()
    if denied:
        return denied
    db.set_setting("auth_mode", "none")
    setup.set_step(setup.STEPS[0])
    setup.forget_code()
    auth.log.warning("setup: login turned off by choice (from %s)", client_ip())
    return jsonify({"ok": True})


@bp.route("/api/setup/step", methods=["POST"])
def api_setup_step():
    denied = _may_continue()
    if denied:
        return denied
    value = _json().get("step")
    if value not in setup.STEPS:
        return jsonify({"error": "unknown step"}), 400
    setup.set_step(value)
    return jsonify({"ok": True, "step": value})


@bp.route("/api/setup/finish", methods=["POST"])
def api_setup_finish():
    denied = _may_continue()
    if denied:
        return denied
    setup.finish()
    return jsonify({"ok": True})


@bp.route("/api/setup/restart", methods=["POST"])
def api_setup_restart():
    denied = _may_continue()
    if denied:
        return denied
    setup.restart()
    return jsonify({"ok": True, "step": setup.step()})


@bp.route("/api/setup/sso", methods=["POST"])
def api_setup_sso():
    """Save the provider and get the link that makes the account by SSO."""
    from .. import oidc

    denied = _new_install() or _code_ok()
    if denied:
        return denied
    data = _json()
    if not (data.get("issuer") or "").strip() or not (data.get("client_id") or "").strip():
        return jsonify({"error": "Fill in the issuer and client ID."}), 400
    try:
        oidc.save_config(data)
        oidc.test()
    except oidc.OidcError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "start": "/auth/oidc/start?ticket=" + setup.new_ticket()})


@bp.route("/api/setup/sso/redirect-uri")
def api_setup_sso_redirect():
    from .. import oidc

    return jsonify({"redirect_uri": oidc.redirect_uri(request.url_root)})
