"""Sign-in routes: state, sign in and out, password, sessions, API tokens and
the sign-in mode. The rules themselves live in app/auth.py."""

from flask import Blueprint, g, jsonify, request

from .. import auth, db
from ..access import clear_session_cookie, client_ip, password_gate, sign_in

bp = Blueprint("auth", __name__)

_WRONG = "Wrong username or password."


def _json():
    return request.get_json(silent=True) or {}


def _need_user():
    """401 response unless a person is signed in (an API token is not one)."""
    if not g.get("session"):
        return jsonify({"error": "sign in first"}), 401
    return None


def _too_many(wait):
    resp = jsonify({"error": f"Too many tries. Wait {wait} seconds.", "retry_after": wait})
    resp.status_code = 429
    resp.headers["Retry-After"] = str(wait)
    return resp


def attempt_login(form):
    """Check a sign-in form. Returns ``(body, status)`` on failure, or a
    function that adds the session cookie to a response on success."""
    mode = auth.mode()
    ip_key = "ip:" + client_ip()
    remember = str(form.get("remember", "true")).lower() not in ("false", "0", "off", "")
    if mode == "token":
        wait = auth.limiter.attempt(ip_key)
        if wait:
            return {"error": f"Too many tries. Wait {wait} seconds.", "retry_after": wait}, 429
        if not auth.check_token(form.get("token") or ""):
            auth.log.warning("sign-in failed: access token from %s", client_ip())
            return {"error": "That token isn't right."}, 401
        auth.limiter.clear(ip_key)
        return lambda resp: _token_session(resp, remember)
    if not auth.password_allowed(mode):
        return {"error": "Password sign-in is turned off."}, 403
    username = (form.get("username") or "").strip()
    keys = auth.login_keys(client_ip(), username)
    wait = auth.limiter.attempt(*keys)
    if wait:
        return {"error": f"Too many tries. Wait {wait} seconds.", "retry_after": wait}, 429
    user = auth.verify_password(username, form.get("password") or "")
    if not user:
        auth.log.warning("sign-in failed: %r from %s", username[:64], client_ip())
        return {"error": _WRONG}, 401
    auth.limiter.clear(*keys)
    return lambda resp: sign_in(resp, user, "password", remember)


def _token_session(resp, remember):
    # Mode "token" has no account yet; the session needs one to belong to,
    # so the first token sign-in makes a placeholder the owner renames when
    # they set a password (Settings > Security).
    user = auth.first_user()
    if not (db.get_setting("auth_mode") or "") and not auth.env_mode():
        # Pin the mode: with an account in the table it would otherwise read
        # as "local", and the placeholder has no password to sign in with.
        db.set_setting("auth_mode", "token")
    if not user:
        uid = auth.create_user("owner")
        user = auth.get_user(uid)
    return sign_in(resp, user, "token", remember)


def end_session(resp):
    session = g.get("session")
    if session:
        auth.delete_session(session["id"])
        auth.log.info("sign-out: %s", session["username"])
    clear_session_cookie(resp)
    return resp


def _oidc_state():
    from .. import oidc

    return oidc.public_state()


@bp.route("/api/auth/state")
def api_auth_state():
    mode = auth.mode()
    session = g.get("session")
    user = auth.get_user(session["user_id"]) if session else None
    # With the login off there's no session, but the mode switch still needs
    # to know whether turning passwords back on would work.
    owner = user or (auth.first_user() if mode == "none" else None)
    return jsonify({
        "mode": mode,
        "mode_locked": bool(auth.env_mode()),
        # False for an install that is open only because it predates
        # accounts (it gets a "set up a login" banner), true once chosen.
        "mode_chosen": bool(auth.env_mode() or db.get_setting("auth_mode")),
        "needs_setup": mode == "setup",
        # Signed in, but the setup wizard's later steps aren't finished.
        "setup_pending": mode != "setup" and (db.get_setting("setup_complete") or "") != "true",
        "signed_in": bool(session) or mode == "none",
        "username": user["username"] if user else None,
        "method": session["method"] if session else None,
        "has_password": bool(owner and owner.get("password_hash")),
        "has_sso": bool(owner and owner.get("oidc_subject")),
        "accounts": auth.user_count(),
        "password_min": auth.PASSWORD_MIN,
        "oidc": _oidc_state(),
    })


@bp.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    result = attempt_login(_json())
    if isinstance(result, tuple):
        body, status = result
        if status == 429:
            return _too_many(body["retry_after"])
        return jsonify(body), status
    return result(jsonify({"ok": True}))


@bp.route("/api/auth/logout", methods=["POST"])
def api_auth_logout():
    return end_session(jsonify({"ok": True}))


@bp.route("/api/auth/confirm", methods=["POST"])
def api_auth_confirm():
    """Type the password again before a sensitive action."""
    denied = _need_user()
    if denied:
        return denied
    user = auth.get_user(g.session["user_id"])
    keys = auth.login_keys(client_ip(), user["username"])
    wait = auth.limiter.attempt(*keys)
    if wait:
        return _too_many(wait)
    if not auth.verify_password(user["username"], _json().get("password") or ""):
        auth.log.warning("password confirmation failed: %s from %s", user["username"], client_ip())
        return jsonify({"error": "Your password isn't right."}), 403
    auth.limiter.clear(*keys)
    auth.confirm_session(g.session["id"])
    return jsonify({"ok": True})


@bp.route("/api/auth/account", methods=["POST"])
def api_auth_account():
    """Make the owner account on an install that has none (or rename the
    placeholder a token sign-in made), and switch to password sign-in.

    New installs make theirs in the setup wizard, which asks for the setup
    code; this is for installs that were already running without accounts,
    where whoever can reach this is already inside the app.
    """
    mode = auth.mode()
    if mode == "setup":
        return jsonify({"error": "Use the setup page."}), 403
    data = _json()
    session = g.get("session")
    placeholder = session and session["method"] == "token"
    if auth.user_count() and not placeholder:
        return jsonify({"error": "There is already an account."}), 409
    err = auth.check_password_rules(data.get("password"))
    if err:
        return jsonify({"error": err}), 400
    name = auth.check_username(data.get("username"))
    if not name:
        return jsonify({"error": "Pick a username without spaces."}), 400
    if placeholder:
        uid = session["user_id"]
        try:
            _rename(uid, name)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 409
        auth.set_password(uid, data["password"])
    else:
        try:
            uid = auth.create_user(name, data["password"])
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
    if not auth.env_mode():
        db.set_setting("auth_mode", "local")
    db.set_setting("setup_complete", "true")
    user = auth.get_user(uid)
    if session:
        auth.delete_other_sessions(uid)
        auth.delete_session(session["id"])
    return sign_in(jsonify({"ok": True}), user, "password")


def _rename(uid, name):
    with db._write_lock:
        conn = db.get_connection()
        try:
            clash = conn.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE AND id != ?",
                                 (name, uid)).fetchone()
            if clash:
                raise ValueError("That username is taken.")
            conn.execute("UPDATE users SET username = ? WHERE id = ?", (name, uid))
            conn.commit()
        finally:
            conn.close()


@bp.route("/api/auth/password", methods=["POST"])
def api_auth_password():
    denied = _need_user()
    if denied:
        return denied
    session = g.session
    user = auth.get_user(session["user_id"])
    data = _json()
    # The current password, sent along, is as good as confirming first.
    if user.get("password_hash") and (data.get("current") or auth.confirmation_needed(session)):
        if not data.get("current"):
            return jsonify({"error": "confirm_password"}), 403
        keys = auth.login_keys(client_ip(), user["username"])
        wait = auth.limiter.attempt(*keys)
        if wait:
            return _too_many(wait)
        if not auth.verify_password(user["username"], data.get("current") or ""):
            return jsonify({"error": "Your current password isn't right."}), 403
        auth.limiter.clear(*keys)
    try:
        auth.set_password(user["id"], data.get("new"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    ended = auth.delete_other_sessions(user["id"], session["id"])
    auth.log.info("password changed: %s (%d other sessions ended)", user["username"], ended)
    return jsonify({"ok": True, "ended": ended})


@bp.route("/api/auth/sessions")
def api_auth_sessions():
    denied = _need_user()
    if denied:
        return denied
    rows = auth.list_sessions(g.session["user_id"])
    for row in rows:
        row["current"] = row["id"] == g.session["id"]
    return jsonify({"sessions": rows})


@bp.route("/api/auth/sessions/<int:session_id>", methods=["DELETE"])
def api_auth_session_delete(session_id):
    denied = _need_user()
    if denied:
        return denied
    auth.delete_session(session_id, g.session["user_id"])
    return jsonify({"ok": True})


@bp.route("/api/auth/sessions/others", methods=["POST"])
def api_auth_sessions_others():
    denied = _need_user()
    if denied:
        return denied
    ended = auth.delete_other_sessions(g.session["user_id"], g.session["id"])
    return jsonify({"ok": True, "ended": ended})


@bp.route("/api/auth/tokens", methods=["GET", "POST"])
def api_auth_tokens():
    denied = _need_user() if auth.mode() != "none" else None
    if denied:
        return denied
    if request.method == "POST":
        denied = password_gate()
        if denied:
            return denied
        tid, raw = auth.create_token(_json().get("name"))
        return jsonify({"id": tid, "token": raw})
    return jsonify({"tokens": auth.list_tokens(), "env_token": bool(auth.env_token())})


@bp.route("/api/auth/tokens/<int:token_id>", methods=["DELETE"])
def api_auth_token_delete(token_id):
    denied = _need_user() if auth.mode() != "none" else None
    if denied:
        return denied
    auth.delete_token(token_id)
    return jsonify({"ok": True})


@bp.route("/api/auth/mode", methods=["POST"])
def api_auth_mode():
    """Change the sign-in mode, refusing changes that would lock the owner out."""
    if auth.env_mode():
        return jsonify({"error": "Set by SMT_AUTH_MODE in the environment."}), 409
    current = auth.mode()
    if current != "none":
        denied = _need_user()
        if denied:
            return denied
    want = (_json().get("mode") or "").strip()
    if want not in auth.SETTABLE_MODES:
        return jsonify({"error": "Unknown sign-in mode."}), 400
    if want == "none":
        denied = password_gate()
        if denied:
            return denied
    session = g.get("session")
    user = auth.get_user(session["user_id"]) if session else auth.first_user()
    if want in ("local", "local+oidc") and not (user and user.get("password_hash")):
        return jsonify({"error": "Set a password first."}), 400
    if want in ("oidc", "local+oidc"):
        from .. import oidc

        if not oidc.configured():
            return jsonify({"error": "Set up single sign-on first."}), 400
        if not (user and user.get("oidc_subject")):
            return jsonify({"error": "Connect your account to single sign-on first."}), 400
    if want == "oidc" and not (session and session["method"] == "oidc"):
        # Proof the SSO sign-in works before the password stops working.
        return jsonify({"error": "Sign in with single sign-on once before turning passwords off."}), 400
    db.set_setting("auth_mode", want)
    auth.log.info("sign-in mode changed: %s -> %s by %s", current, want,
                  user["username"] if user else "(no account)")
    return jsonify({"ok": True, "mode": want})
