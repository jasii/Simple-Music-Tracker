"""Accounts, sign-in sessions, API tokens and guessing limits.

Who may use the app is decided by the sign-in mode (``mode()``):

- ``none``: no login. Either chosen on purpose (a reverse proxy does the
  signing in, or the app never leaves the machine) or an install from before
  accounts existed, which keeps working as it did until its owner sets one up.
- ``token``: an install that had only the old shared access token
  (``SMT_AUTH_TOKEN`` or the ``auth_token`` setting) and no account yet. The
  token signs a browser in until an account is made.
- ``local``: username and password.
- ``oidc`` / ``local+oidc``: single sign-on, alone or next to the password.
- ``setup``: a new install nobody has set up. Only the setup wizard answers
  (app/setup.py).

``SMT_AUTH_MODE`` in the environment overrides the stored mode, which is how
an owner who locked themselves out gets back in (set it to ``none`` or
``local`` and restart). ``python -m app.auth reset-password <username>`` sets
a new password from a shell.

Sessions live in the ``sessions`` table. The browser's cookie holds 32 random
bytes and the table holds only their SHA-256, so a copy of the database is
not a set of working logins. API tokens are stored the same way.
"""

import getpass
import hashlib
import hmac
import logging
import os
import secrets
import sys
import threading
import time

from werkzeug.security import check_password_hash, generate_password_hash

from . import db

log = logging.getLogger("app.auth")

MODES = ("none", "token", "local", "oidc", "local+oidc")
SETTABLE_MODES = ("none", "local", "oidc", "local+oidc")

# Settings that decide who gets in. The general settings endpoint may not
# write them and backups neither carry nor restore them: restoring someone
# else's backup must not change how this app is signed into.
PROTECTED_PREFIXES = ("auth_", "oidc_", "setup_")

PASSWORD_MIN = 10
# Hashing is the expensive part of a login; a cap stops a megabyte password
# being used to burn CPU.
PASSWORD_MAX = 256
USERNAME_MAX = 64

# Sessions: idle limits (since last use) and an absolute one.
REMEMBER_IDLE = 30 * 86400
SHORT_IDLE = 12 * 3600
ABSOLUTE = 90 * 86400
# last_seen_at is written at most this often per session.
TOUCH_EVERY = 60
# How long re-entering the password covers sensitive actions.
CONFIRM_FOR = 10 * 60

COOKIE = "smt_session"
SECURE_COOKIE = "__Host-smt_session"
TOKEN_PREFIX = "smt_"


def is_protected(key):
    return str(key).startswith(PROTECTED_PREFIXES)


def _hash(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def _now():
    return time.time()


# --- mode --------------------------------------------------------------------

def env_mode():
    value = (os.environ.get("SMT_AUTH_MODE") or "").strip().lower()
    return value if value in MODES else ""


def env_token():
    return (os.environ.get("SMT_AUTH_TOKEN") or "").strip()


def needs_setup():
    """A new install nobody has set up yet."""
    if env_mode() or (db.get_setting("auth_mode") or ""):
        return False
    return (db.get_setting("setup_complete") or "") != "true" and not user_count()


def mode():
    forced = env_mode()
    if forced:
        return forced
    stored = (db.get_setting("auth_mode") or "").strip()
    if stored in MODES:
        return stored
    if user_count():
        return "local"
    if needs_setup():
        return "setup"
    if env_token():
        return "token"
    return "none"


def password_allowed(m=None):
    return (m or mode()) in ("local", "local+oidc")


def oidc_allowed(m=None):
    return (m or mode()) in ("oidc", "local+oidc")


# --- users -------------------------------------------------------------------

_count_cache = {"n": None, "generation": 0}
_count_lock = threading.Lock()
_dummy = {"hash": None}


def user_count():
    with _count_lock:
        n, generation = _count_cache["n"], _count_cache["generation"]
    if n is None:
        conn = db.get_connection()
        try:
            n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        finally:
            conn.close()
        with _count_lock:
            # Not kept when an invalidate landed while we were counting.
            if generation == _count_cache["generation"]:
                _count_cache["n"] = n
    return n


def invalidate():
    with _count_lock:
        _count_cache["n"] = None
        _count_cache["generation"] += 1


def check_username(name):
    name = (name or "").strip()
    if not name or len(name) > USERNAME_MAX or any(c.isspace() for c in name):
        return None
    return name


def check_password_rules(pw):
    """An error message, or None when *pw* is acceptable."""
    if not isinstance(pw, str) or len(pw) < PASSWORD_MIN:
        return f"Use at least {PASSWORD_MIN} characters."
    if len(pw) > PASSWORD_MAX:
        return f"Use at most {PASSWORD_MAX} characters."
    return None


def _user_row(row):
    return dict(row) if row else None


def get_user(user_id):
    conn = db.get_connection()
    try:
        return _user_row(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())
    finally:
        conn.close()


def get_user_by_name(name):
    conn = db.get_connection()
    try:
        return _user_row(conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", ((name or "").strip(),)).fetchone())
    finally:
        conn.close()


def first_user():
    conn = db.get_connection()
    try:
        return _user_row(conn.execute("SELECT * FROM users ORDER BY id LIMIT 1").fetchone())
    finally:
        conn.close()


def create_user(username, password=None, oidc_issuer=None, oidc_subject=None):
    """Make an account and return its id. Raises ValueError on bad input."""
    name = check_username(username)
    if not name:
        raise ValueError("Pick a username without spaces.")
    pw_hash = None
    if password is not None:
        err = check_password_rules(password)
        if err:
            raise ValueError(err)
        pw_hash = generate_password_hash(password, method="scrypt")
    with db._write_lock:
        conn = db.get_connection()
        try:
            if conn.execute("SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (name,)).fetchone():
                raise ValueError("That username is taken.")
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, oidc_issuer, oidc_subject, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, pw_hash, oidc_issuer, oidc_subject, _now()),
            )
            conn.commit()
            uid = cur.lastrowid
        finally:
            conn.close()
    invalidate()
    log.info("account created: %s", name)
    return uid


def set_password(user_id, password):
    err = check_password_rules(password)
    if err:
        raise ValueError(err)
    with db._write_lock:
        conn = db.get_connection()
        try:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                         (generate_password_hash(password, method="scrypt"), user_id))
            conn.commit()
        finally:
            conn.close()


def set_oidc_identity(user_id, issuer, subject):
    with db._write_lock:
        conn = db.get_connection()
        try:
            conn.execute("UPDATE users SET oidc_issuer = ?, oidc_subject = ? WHERE id = ?",
                         (issuer, subject, user_id))
            conn.commit()
        finally:
            conn.close()


def user_by_oidc(issuer, subject):
    conn = db.get_connection()
    try:
        return _user_row(conn.execute(
            "SELECT * FROM users WHERE oidc_issuer = ? AND oidc_subject = ?",
            (issuer, subject)).fetchone())
    finally:
        conn.close()


def verify_password(username, password):
    """The user when *password* is theirs, else None.

    An unknown name still costs one hash check against a fixed hash, so the
    time taken doesn't tell anyone which names exist.
    """
    if not isinstance(password, str) or len(password) > PASSWORD_MAX:
        return None
    user = get_user_by_name(username) if check_username(username) else None
    if not user or not user.get("password_hash"):
        if _dummy["hash"] is None:
            _dummy["hash"] = generate_password_hash(secrets.token_hex(16), method="scrypt")
        check_password_hash(_dummy["hash"], password)
        return None
    return user if check_password_hash(user["password_hash"], password) else None


def touch_login(user_id):
    with db._write_lock:
        conn = db.get_connection()
        try:
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (_now(), user_id))
            conn.commit()
        finally:
            conn.close()


# --- sessions ----------------------------------------------------------------

def create_session(user_id, method, remember=True, user_agent="", ip=""):
    """Start a session; returns the raw value for the cookie."""
    raw = secrets.token_urlsafe(32)
    now = _now()
    with db._write_lock:
        conn = db.get_connection()
        try:
            conn.execute(
                "INSERT INTO sessions (user_id, token_hash, created_at, last_seen_at, expires_at, "
                "remember, user_agent, ip, method) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, _hash(raw), now, now, now + ABSOLUTE, 1 if remember else 0,
                 (user_agent or "")[:300], (ip or "")[:64], method),
            )
            conn.commit()
        finally:
            conn.close()
    return raw


def _alive(row, now):
    idle = REMEMBER_IDLE if row["remember"] else SHORT_IDLE
    return row["expires_at"] > now and row["last_seen_at"] + idle > now


def session_for(raw):
    """The live session (with its user) for a cookie value, else None."""
    if not raw or len(raw) > 128:
        return None
    now = _now()
    conn = db.get_connection()
    try:
        row = conn.execute(
            "SELECT s.*, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ?", (_hash(raw),)).fetchone()
    finally:
        conn.close()
    if not row or not _alive(row, now):
        return None
    session = dict(row)
    if now - row["last_seen_at"] >= TOUCH_EVERY:
        with db._write_lock:
            conn = db.get_connection()
            try:
                conn.execute("UPDATE sessions SET last_seen_at = ? WHERE id = ?", (now, row["id"]))
                conn.commit()
            finally:
                conn.close()
    return session


def confirm_session(session_id):
    """Note that this session's owner has just typed their password again."""
    with db._write_lock:
        conn = db.get_connection()
        try:
            conn.execute("UPDATE sessions SET confirmed_until = ? WHERE id = ?",
                         (_now() + CONFIRM_FOR, session_id))
            conn.commit()
        finally:
            conn.close()


def confirmation_needed(session):
    """True when *session* has to type the password before a sensitive action.

    Only where there is a password to type: not with the login off, not with
    passwords turned off (single sign-on only), and not for an account that
    never had one.
    """
    if mode() in ("none", "oidc"):
        return False
    user = get_user(session["user_id"])
    if not user or not user.get("password_hash"):
        return False
    return (session.get("confirmed_until") or 0) <= _now()


def list_sessions(user_id):
    now = _now()
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT id, created_at, last_seen_at, expires_at, remember, user_agent, ip, method "
            "FROM sessions WHERE user_id = ? ORDER BY last_seen_at DESC", (user_id,)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows if _alive(r, now)]


def delete_session(session_id, user_id=None):
    with db._write_lock:
        conn = db.get_connection()
        try:
            if user_id is None:
                conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            else:
                conn.execute("DELETE FROM sessions WHERE id = ? AND user_id = ?", (session_id, user_id))
            conn.commit()
        finally:
            conn.close()


def delete_other_sessions(user_id, keep_id=None):
    with db._write_lock:
        conn = db.get_connection()
        try:
            cur = conn.execute("DELETE FROM sessions WHERE user_id = ? AND id IS NOT ?", (user_id, keep_id))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


def purge_expired():
    """Remove sessions past their limits. Run daily by the scheduler."""
    now = _now()
    with db._write_lock:
        conn = db.get_connection()
        try:
            cur = conn.execute(
                "DELETE FROM sessions WHERE expires_at <= ? OR "
                "(remember = 1 AND last_seen_at <= ?) OR (remember = 0 AND last_seen_at <= ?)",
                (now, now - REMEMBER_IDLE, now - SHORT_IDLE))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


# --- API tokens --------------------------------------------------------------

def create_token(name):
    name = (name or "").strip()[:80] or "API token"
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    with db._write_lock:
        conn = db.get_connection()
        try:
            cur = conn.execute(
                "INSERT INTO api_tokens (name, token_hash, created_at) VALUES (?, ?, ?)",
                (name, _hash(raw), _now()))
            conn.commit()
            tid = cur.lastrowid
        finally:
            conn.close()
    log.info("API token created: %s", name)
    return tid, raw


def list_tokens():
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT id, name, created_at, last_used_at FROM api_tokens ORDER BY created_at DESC").fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def delete_token(token_id):
    with db._write_lock:
        conn = db.get_connection()
        try:
            cur = conn.execute("DELETE FROM api_tokens WHERE id = ?", (token_id,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


# An SMT_AUTH_TOKEN this long can't be guessed; a shorter one may be a word
# somebody chose, so it stays behind the guess limiter.
STRONG_TOKEN = 32


def check_token(raw, strong_only=False):
    """True when *raw* is ``SMT_AUTH_TOKEN`` or a stored API token.

    *strong_only* leaves out an ``SMT_AUTH_TOKEN`` short enough to guess.
    """
    raw = (raw or "").strip()
    if not raw or len(raw) > 256:
        return False
    env = env_token()
    if env and not (strong_only and len(env) < STRONG_TOKEN) and hmac.compare_digest(raw.encode(), env.encode()):
        return True
    conn = db.get_connection()
    try:
        row = conn.execute("SELECT id, last_used_at FROM api_tokens WHERE token_hash = ?",
                           (_hash(raw),)).fetchone()
    finally:
        conn.close()
    if not row:
        return False
    now = _now()
    if not row["last_used_at"] or now - row["last_used_at"] >= TOUCH_EVERY:
        with db._write_lock:
            conn = db.get_connection()
            try:
                conn.execute("UPDATE api_tokens SET last_used_at = ? WHERE id = ?", (now, row["id"]))
                conn.commit()
            finally:
                conn.close()
    return True


# --- guessing limits ---------------------------------------------------------

FREE_FAILURES = 5
MAX_WAIT = 15 * 60
# A name alone is counted across every address, so anyone can add to it: it
# gets far more room and a short wait, or they could lock the owner out.
USER_FREE_FAILURES = 50
USER_MAX_WAIT = 30


def login_keys(ip, username):
    """The limiter keys for a password guess."""
    name = username.lower()
    return f"pair:{ip} {name}", f"ip:{ip}", f"user:{name}"


class Limiter:
    """Failed attempts per key: a few free, then a wait that doubles. The
    count halves for every MAX_WAIT without a failure.

    In memory: the app runs as one process, and a restart forgetting the
    counts costs an attacker a restart they can't cause.
    """

    def __init__(self):
        self._fails = {}  # key -> (count, last failure, wait until)
        self._lock = threading.Lock()

    def attempt(self, *keys):
        """Seconds to wait before any of *keys* may try; 0 = go ahead.

        Going ahead is counted as a failure at once, so parallel requests
        can't all pass before one is counted. Call clear() on success.
        """
        now = _now()
        with self._lock:
            wait = max([0] + [int(self._fails[k][2] - now) + 1 for k in keys
                              if k in self._fails and self._fails[k][2] > now])
            if wait:
                return wait
            if len(self._fails) > 10000:
                self._fails = {k: v for k, v in self._fails.items() if v[1] > now - 86400}
            for k in keys:
                free, cap = ((USER_FREE_FAILURES, USER_MAX_WAIT) if k.startswith("user:")
                             else (FREE_FAILURES, MAX_WAIT))
                count, last, _ = self._fails.get(k, (0, now, 0))
                count = (count >> int((now - last) // MAX_WAIT)) + 1
                until = now + min(cap, 2 ** (count - free)) if count >= free else 0
                self._fails[k] = (count, now, until)
            return 0

    def limited(self, key):
        """True while *key* has to wait. Counts nothing."""
        with self._lock:
            return key in self._fails and self._fails[key][2] > _now()

    def clear(self, *keys):
        with self._lock:
            for k in keys:
                self._fails.pop(k, None)

    def reset(self):
        with self._lock:
            self._fails.clear()


limiter = Limiter()


# --- old access token --------------------------------------------------------

def migrate_legacy_token(conn):
    """The old ``auth_token`` setting becomes a named API token.

    Called from db.init_db. The install keeps needing that token (mode
    ``token``) until its owner makes an account.
    """
    row = conn.execute("SELECT value FROM settings WHERE key = 'auth_token'").fetchone()
    value = (row["value"] if row else "") or ""
    if not value.strip():
        return
    conn.execute("INSERT INTO api_tokens (name, token_hash, created_at) VALUES (?, ?, ?)",
                 ("Access token (migrated)", _hash(value.strip()), _now()))
    conn.execute("DELETE FROM settings WHERE key = 'auth_token'")
    conn.execute(
        "INSERT INTO settings (key, value) VALUES ('auth_mode', 'token') "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value")


# --- command line ------------------------------------------------------------

def _cli(argv):
    usage = "usage: python -m app.auth reset-password <username> | list-users"
    if not argv:
        print(usage)
        return 2
    db.init_db()
    if argv[0] == "list-users":
        conn = db.get_connection()
        try:
            for row in conn.execute("SELECT username, password_hash IS NOT NULL AS pw, oidc_subject FROM users"):
                kinds = ", ".join(k for k, on in (("password", row["pw"]), ("sso", row["oidc_subject"])) if on)
                print(f"{row['username']}  ({kinds or 'no sign-in method'})")
        finally:
            conn.close()
        return 0
    if argv[0] == "reset-password" and len(argv) == 2:
        user = get_user_by_name(argv[1])
        if not user:
            print(f"No account called {argv[1]!r}.")
            return 1
        pw = getpass.getpass("New password: ")
        if pw != getpass.getpass("Again: "):
            print("Those don't match.")
            return 1
        try:
            set_password(user["id"], pw)
        except ValueError as exc:
            print(exc)
            return 1
        ended = delete_other_sessions(user["id"])
        log.info("password reset from the command line for %s", user["username"])
        print(f"Password changed; {ended} session(s) signed out.")
        if not password_allowed():
            print(f"Note: sign-in mode is {mode()!r}; set SMT_AUTH_MODE=local to sign in with it.")
        return 0
    print(usage)
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
