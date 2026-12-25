"""Notification bodies: values never break the JSON or the headers."""
import json

import pytest

from app import webhooks
from app.plugins.notifier import get_plugin


class _Resp:
    status_code = 200
    ok = True


@pytest.fixture()
def sent(monkeypatch):
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return _Resp()

    monkeypatch.setattr(webhooks.ratelimit, "request", request)
    monkeypatch.setattr(webhooks.ratelimit, "post", lambda url, **kw: request("POST", url, **kw))
    return calls


NASTY = 'A "quoted" \\ title\nwith {artist} and {title}'


def _fire(db, template, title, sent):
    db.set_setting("webhook_url", "http://10.0.0.5/hook")
    db.set_setting("webhook_template", template)
    ok, _ = webhooks.fire({"name": "Band"}, {"title": title})
    assert ok
    return sent[-1][2]


@pytest.mark.parametrize("title", [NASTY, 'say "hi"', "back\\slash", "two\nlines", "{title}"])
def test_default_template_stays_json(db, sent, title):
    kwargs = _fire(db, "", title, sent)
    body = json.loads(kwargs["data"])
    assert body["title"] == title and body["artist"] == "Band"
    assert kwargs["headers"]["Content-Type"] == "application/json"


def test_unquoted_numeric_placeholder(db, sent):
    kwargs = _fire(db, '{"n": {title}, "s": "{artist}"}', "1989", sent)
    assert json.loads(kwargs["data"]) == {"n": 1989, "s": "Band"}


def test_unparseable_json_template_escapes_values(db, sent):
    kwargs = _fire(db, '{"n": {release_date}0, "t": "{title}"}', NASTY, sent)
    assert json.loads(kwargs["data"]) == {"n": 0, "t": NASTY}


def test_plain_text_template_is_raw(db, sent):
    kwargs = _fire(db, "New from {artist}: {title} {unknown}", NASTY, sent)
    assert kwargs["data"].decode() == f"New from Band: {NASTY} {{unknown}}"


def test_plain_text_opening_with_a_placeholder_is_raw(db, sent):
    kwargs = _fire(db, "{artist}: {title}", NASTY, sent)
    assert kwargs["data"].decode() == f"Band: {NASTY}"


def test_ntfy_publishes_utf8_json(db, sent):
    db.set_setting("notifier_ntfy_enabled", "true")
    db.set_setting("notifier_ntfy_server", "http://ntfy.local/")
    db.set_setting("notifier_ntfy_topic", "music")
    db.set_setting("notifier_ntfy_token", "tk_abc\n123456")
    get_plugin("notifier", "ntfy").send("夜に駆ける", "YOASOBI\nout now", url="http://x/\ny")
    _method, url, kwargs = sent[-1]
    assert url == "http://ntfy.local"
    assert kwargs["json"] == {"topic": "music", "title": "夜に駆ける",
                              "message": "YOASOBI\nout now", "click": "http://x/\ny"}
    assert kwargs["headers"] == {"Authorization": "Bearer tk_abc123456"}
