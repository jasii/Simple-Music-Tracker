"""Webhook delivery for notify-subscribed artists.

When a new upcoming release is detected for an artist the user subscribed to
with "notify", a webhook is fired. The payload is a JSON body the user can
customise from the settings page using simple {placeholders}.
"""

import json
import re

import requests

from . import db, netguard, ratelimit
from .redact import redact

DEFAULT_TEMPLATE = json.dumps(
    {
        "event": "new_release",
        "artist": "{artist}",
        "title": "{title}",
        "release_date": "{release_date}",
        "type": "{type}",
        "image": "{image_url}",
    },
    indent=2,
)


def _one_line(value):
    """A header value can't hold a line break."""
    return str(value).replace("\r", "").replace("\n", "")


def _parse_headers(raw):
    """Accept either a JSON object or simple 'Key: Value' lines."""
    raw = (raw or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return {str(k): _one_line(v) for k, v in parsed.items()}
    except ValueError:
        pass
    headers = {}
    for line in raw.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            headers[key.strip()] = value.strip()
    return headers


def _render(template, context):
    """Fill the {placeholders} in one pass, so a value is never read as one.

    A template that is JSON is filled inside its strings and written out again,
    which escapes whatever the values hold. One that only becomes JSON once
    filled (``{"n": {title}}``) has each value escaped instead. Anything else
    is plain text and gets the values as they are.
    """
    values = {k: str(v if v is not None else "") for k, v in context.items()}
    pattern = re.compile("{(%s)}" % "|".join(map(re.escape, values)))

    def fill(text, escape=False):
        def value(match):
            found = values[match.group(1)]
            return json.dumps(found, ensure_ascii=False)[1:-1] if escape else found

        return pattern.sub(value, text)

    def walk(node):
        if isinstance(node, str):
            return fill(node)
        if isinstance(node, list):
            return [walk(item) for item in node]
        if isinstance(node, dict):
            return {key: walk(item) for key, item in node.items()}
        return node

    try:
        parsed = json.loads(template)
    except ValueError:
        escaped = fill(template, escape=True)
        try:
            json.loads(escaped)
        except ValueError:
            return fill(template)  # plain text, even one opening with "{artist}"
        return escaped
    return json.dumps(walk(parsed), ensure_ascii=False, indent=2)


def fire(artist, release):
    """Send a webhook for *artist* / *release*. Returns (ok, message)."""
    url = db.get_setting("webhook_url")
    if not url:
        return False, "no webhook configured"

    method = (db.get_setting("webhook_method") or "POST").upper()
    template = db.get_setting("webhook_template") or DEFAULT_TEMPLATE
    headers = _parse_headers(db.get_setting("webhook_headers"))

    context = {
        "artist": artist["name"],
        "title": release["title"],
        "release_date": release.get("release_date") or "",
        "type": release.get("primary_type") or "",
        "image_url": release.get("image_url") or "",
    }
    body = _render(template, context)

    # Send JSON if the body parses as JSON, otherwise as raw text.
    send_kwargs = {"timeout": 15, "headers": headers}
    try:
        json.loads(body)
        headers.setdefault("Content-Type", "application/json")
        send_kwargs["data"] = body.encode("utf-8")
    except ValueError:
        send_kwargs["data"] = body.encode("utf-8")

    # The URL is typed in Settings and usually points at something on the
    # home network (Home Assistant, n8n), so private addresses are allowed
    # unless allow_private_webhooks is turned off. Redirects aren't followed.
    allow_private = (db.get_setting("allow_private_webhooks") or "true") != "false"
    try:
        netguard.check(url, allow_private)
    except netguard.Blocked as exc:
        return False, str(exc)
    send_kwargs["allow_redirects"] = False

    try:
        resp = ratelimit.request(method, url, max_wait=30, **send_kwargs)
        ok = resp.status_code < 400
        return ok, f"{resp.status_code}"
    except (requests.RequestException, UnicodeError) as exc:
        return False, redact(exc)


def send_test():
    """Fire a sample webhook so users can verify their configuration."""
    sample_artist = {"name": "Test Artist"}
    sample_release = {
        "title": "Test Album",
        "release_date": "2099-01-01",
        "primary_type": "Album",
        "image_url": "",
    }
    return fire(sample_artist, sample_release)
