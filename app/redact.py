"""Masking secrets in text that leaves the app: log lines and error messages.

A ``requests`` exception quotes the whole URL, and for several services the
URL is the credential. Two passes: the values actually stored in Settings, then
URL shapes that carry a secret whether or not it's one of ours.
"""

import re
import threading
from urllib.parse import urlsplit

MASK = "***"
_MIN_LENGTH = 6  # shorter values would blank ordinary words

_PATTERNS = (
    # Query parameters: Last.fm, Gotify, Subsonic (u, t, s, p) and the usual names.
    re.compile(r"""([?&](?:api_key|token|apikey|key|t|s|u|p|password|secret|sig)=)"""
               r"""[^&#\s'"<>]+""", re.IGNORECASE),
    # user:password@host
    re.compile(r"""([a-z][a-z0-9+.-]*://)[^/?#\s'"<>]+(?=@)""", re.IGNORECASE),
    # Discord and Slack webhook paths.
    re.compile(r"""(/api(?:/v\d+)?/webhooks/|/services/)[^\s'"<>)]+"""),
)

_busy = threading.local()


def _url_parts(value):
    """The secret pieces of a stored URL, as an error might quote them alone."""
    from requests.utils import requote_uri

    out = []
    for url in (value, requote_uri(value)):
        parts = urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        out += [url, path if path.strip("/") else "", parts.password or ""]
    return out


def _stored_secrets():
    # Imported here: log.py loads this before the rest of the app.
    from . import db, plugins, secrets_policy, webhooks

    # The fields are read off the plugins rather than through describe(),
    # which asks each one about its state: too much to do per log line.
    keys = set(secrets_policy._FIXED)
    for kind in plugins.kinds():
        for plugin in plugins.get_plugins(kind):
            for field in getattr(plugin, "config_fields", None) or []:
                if field.get("secret") or field.get("type") == "password":
                    keys.add(field.get("key"))
    settings = db.get_all_settings()
    found = set()
    for key in keys:
        value = str(settings.get(key) or "").strip()
        if not value:
            continue
        found.add(value)
        if key == "webhook_headers":
            for header in webhooks._parse_headers(value).values():
                found.update((header, header.rpartition(" ")[2]))
        elif "://" in value:
            found.update(_url_parts(value))
    return sorted((v for v in found if len(v) >= _MIN_LENGTH), key=len, reverse=True)


def redact(text):
    """*text* with anything secret replaced by ``***``. Never raises."""
    try:
        text = str(text)
    except Exception:  # noqa: BLE001 - a broken __str__ has nothing to show
        return MASK
    # Reading the settings can itself log, which would land back here.
    if not getattr(_busy, "on", False):
        _busy.on = True
        try:
            for value in _stored_secrets():
                text = text.replace(value, MASK)
        except Exception:  # noqa: BLE001, S110 - no database: patterns still apply
            pass
        finally:
            _busy.on = False
    for pattern in _PATTERNS:
        text = pattern.sub(lambda m: m.group(1) + MASK, text)
    return text
