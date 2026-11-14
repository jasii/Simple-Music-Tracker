"""First-run setup: the setup code, and the wizard's progress.

A new install (no account, never set up; see ``auth.needs_setup``) answers
nothing but the setup wizard. Making the account there needs the **setup
code**, so whoever happens to reach a fresh install before its owner can't
claim it. The code is printed to the log (``docker logs``) and written to
``setup-code.txt`` next to the database, or preset with ``SMT_SETUP_CODE``.
It is deleted once the account exists or "No login" is chosen.

After the account, the wizard walks through the library, Last.fm and
optional services (``STEPS``). Progress is the ``setup_step`` setting, so
closing the tab and coming back resumes; ``setup_complete`` ends it.
"""

import hmac
import logging
import os
import secrets
import threading
import time

from . import auth, db

log = logging.getLogger("app.setup")

# Wizard steps after the account, in order.
STEPS = ("library", "lastfm", "extras", "done")
# No 0/O or 1/I/L: the code is read off a log and typed.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_lock = threading.Lock()
_code = {"value": None}


def code_path():
    return os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), "setup-code.txt")


def _normal(value):
    return "".join(ch for ch in str(value or "").upper() if ch.isalnum())


def current_code():
    """The setup code, made (and announced) the first time it's needed."""
    with _lock:
        if _code["value"]:
            return _code["value"]
        preset = _normal(os.environ.get("SMT_SETUP_CODE"))
        if preset:
            _code["value"] = preset
            return preset
        path = code_path()
        try:
            with open(path, encoding="utf-8") as fh:
                saved = _normal(fh.read())
        except OSError:
            saved = ""
        if saved:
            _code["value"] = saved
        else:
            raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
            _code["value"] = raw
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(pretty(raw) + "\n")
            except OSError:
                log.warning("couldn't write %s; the code is only in this log", path)
        return _code["value"]


def pretty(code):
    return f"{code[:4]}-{code[4:]}" if len(code) == 8 else code


def announce():
    """Log the setup code when the install is waiting to be set up."""
    if not auth.needs_setup():
        return
    code = current_code()
    preset = bool(_normal(os.environ.get("SMT_SETUP_CODE")))
    log.warning(
        "\n\n  This install isn't set up yet. Open the app in a browser and enter\n"
        "  the setup code%s\n\n      %s\n\n",
        " from SMT_SETUP_CODE." if preset else f" (also saved in {code_path()}):",
        "(as set)" if preset else pretty(code))


def check_code(given):
    expected = current_code()
    return bool(expected) and hmac.compare_digest(_normal(given).encode(), expected.encode())


def forget_code():
    """The account exists: the code has done its job."""
    with _lock:
        _code["value"] = None
        try:
            os.remove(code_path())
        except OSError:
            pass


def step():
    value = db.get_setting("setup_step") or ""
    return value if value in STEPS else STEPS[0]


def pending():
    """Set up enough to sign in to, but the wizard isn't finished."""
    return (db.get_setting("setup_complete") or "") != "true"


def set_step(value):
    if value in STEPS:
        db.set_setting("setup_step", value)


def finish():
    db.set_setting("setup_complete", "true")
    db.set_setting("setup_step", "")
    log.info("setup finished")


def restart():
    """Settings > System > "Run setup again": the steps after the account."""
    db.set_setting("setup_complete", "")
    db.set_setting("setup_step", STEPS[0])


# --- single sign-on during setup ------------------------------------------------
# The wizard's SSO path saves the provider (with the setup code), then sends
# the browser through the provider with a one-time ticket. Without the
# ticket, anyone with an account at that provider could finish setup.
_tickets = {}
TICKET_SECONDS = 900


def new_ticket():
    ticket = secrets.token_urlsafe(24)
    with _lock:
        now = time.time()
        for key in [k for k, until in _tickets.items() if until < now]:
            _tickets.pop(key, None)
        _tickets[ticket] = now + TICKET_SECONDS
    return ticket


def ticket_valid(ticket):
    with _lock:
        until = _tickets.get(ticket or "")
    return bool(until and until > time.time())


def use_ticket(ticket):
    with _lock:
        until = _tickets.pop(ticket or "", None)
    return bool(until and until > time.time())
