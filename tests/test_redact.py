"""Secrets must not reach API answers or log lines."""
import logging

import pytest
import requests

from app import lastfm, log, webhooks
from app.plugins.library import subsonic
from app.plugins.notifier import get_plugin
from app.redact import redact

# Added before caplog's handler, so the filter has run by the time it looks.
log.setup()


@pytest.fixture(autouse=True)
def loud(monkeypatch):
    """caught() quietens repeats; each test wants its own warning."""
    monkeypatch.setattr(log, "_last", {})


DISCORD = "https://discord.com/api/webhooks/123456/dIsCoRdSeCrEt"
SLACK = "https://hooks.slack.com/services/T000/B000/sLaCkSeCrEt"
HOOK = "http://ha.local:8123/api/webhook/hOmEsEcReT"


def _fail_with(text):
    def fail(*_args, **_kwargs):
        raise requests.ConnectionError(f"Max retries exceeded with url: {text} (Caused by x)")

    return fail


@pytest.mark.parametrize("text, secret", [
    ("/2.0/?method=x&api_key=ABCDEF123456&format=json", "ABCDEF123456"),
    ("/message?token=gOtIfYtOk", "gOtIfYtOk"),
    ("/rest/ping?u=alice&t=0123abcd&s=feedbeef", "0123abcd"),
    ("/rest/ping?u=alice&t=0123abcd&s=feedbeef", "feedbeef"),
    ("/rest/ping?u=alice&t=0123abcd&s=feedbeef", "alice"),
    ("http://bob:hunter22@nas.local/x", "hunter22"),
    ("/api/webhooks/123456/dIsCoRdSeCrEt", "dIsCoRdSeCrEt"),
    ("/api/v10/webhooks/123456/dIsCoRdSeCrEt", "dIsCoRdSeCrEt"),
    ("/services/T000/B000/sLaCkSeCrEt", "sLaCkSeCrEt"),
])
def test_patterns(text, secret):
    assert secret not in redact(f"failed: {text} (Caused by x)")


def test_stored_values_and_their_url_parts(db):
    db.set_setting("webhook_url", HOOK)
    db.set_setting("lastfm_api_key", "k3yk3yk3y")
    db.set_setting("webhook_headers", "Authorization: Bearer hEaDeRtOk")
    for text, secret in [(f"at {HOOK}", "hOmEsEcReT"),
                         ("url: /api/webhook/hOmEsEcReT", "hOmEsEcReT"),
                         ("key k3yk3yk3y refused", "k3yk3yk3y"),
                         ("bad header 'Bearer hEaDeRtOk'", "hEaDeRtOk")]:
        assert secret not in redact(text)


def test_never_raises(db, monkeypatch):
    monkeypatch.setattr(db, "get_all_settings", lambda: 1 / 0)
    assert redact("?token=abc") == "?token=***"
    assert redact(None) == "None"


def test_log_lines_and_tracebacks(caplog):
    try:
        raise requests.ConnectionError(f"url: {DISCORD}?token=tOkEn123")
    except requests.ConnectionError:
        log.caught("delivery failed")
        logging.getLogger("app.x").error("boom %s", SLACK, exc_info=True)
    assert "delivery failed" in caplog.text and "Traceback" in caplog.text
    for secret in ("dIsCoRdSeCrEt", "tOkEn123", "sLaCkSeCrEt"):
        assert secret not in caplog.text


@pytest.mark.parametrize("url", [DISCORD, SLACK, HOOK])
def test_webhook_test_hides_the_url(db, client, monkeypatch, caplog, url):
    db.set_setting("webhook_url", url)
    monkeypatch.setattr(webhooks.netguard, "check", lambda *a: None)
    path = "/" + url.split("/", 3)[3]
    monkeypatch.setattr(webhooks.ratelimit, "request", _fail_with(path))
    resp = client.post("/api/webhook/test")
    secret = url.rsplit("/", 1)[1]
    assert resp.get_json()["ok"] is False
    assert secret not in resp.get_data(as_text=True) and secret not in caplog.text


@pytest.mark.parametrize("key, settings, path, secret", [
    ("discord", {"notifier_discord_webhook": DISCORD},
     "/api/webhooks/123456/dIsCoRdSeCrEt", "dIsCoRdSeCrEt"),
    ("gotify", {"notifier_gotify_server": "http://g.local",
                "notifier_gotify_token": "gOtIfYtOk"},
     "/message?token=gOtIfYtOk", "gOtIfYtOk"),
    ("ntfy", {"notifier_ntfy_server": "http://u:nTfYpAsS@n.local",
              "notifier_ntfy_topic": "music"},
     "http://u:nTfYpAsS@n.local", "nTfYpAsS"),
])
def test_notifier_errors(db, monkeypatch, caplog, key, settings, path, secret):
    db.set_setting(f"notifier_{key}_enabled", "true")
    for name, value in settings.items():
        db.set_setting(name, value)
    monkeypatch.setattr(webhooks.ratelimit, "post", _fail_with(path))
    plugin = get_plugin("notifier", key)
    ok, message = plugin.check()
    assert not ok and secret not in message
    try:
        plugin.send("t", "m")
    except RuntimeError:
        log.caught("send failed")
    assert "send failed" in caplog.text and secret not in caplog.text


def test_lastfm_key_check(db, client, monkeypatch):
    db.set_setting("lastfm_api_key", "k3yk3yk3y")
    monkeypatch.setattr(lastfm.ratelimit, "get", _fail_with("/2.0/?api_key=k3yk3yk3y"))
    body = client.get("/api/health/lastfm-key").get_data(as_text=True)
    assert "Could not reach Last.fm" in body and "k3yk3yk3y" not in body


def test_subsonic_error(monkeypatch, caplog):
    cfg = {"url": "http://nd.local", "user": "alice", "token": "0123abcd", "salt": "feedbeef"}
    monkeypatch.setattr(subsonic.requests, "get",
                        _fail_with("/rest/ping?u=alice&t=0123abcd&s=feedbeef"))
    with pytest.raises(RuntimeError) as err:
        subsonic._get(cfg, "ping")
    assert "0123abcd" not in str(err.value) and "feedbeef" not in str(err.value)
    try:
        subsonic._get(cfg, "ping")
    except RuntimeError:
        log.caught("ping failed")
    assert "0123abcd" not in caplog.text and "feedbeef" not in caplog.text


def test_webhook_url_is_masked_and_kept(db, client):
    db.set_setting("webhook_url", DISCORD)
    data = client.get("/api/settings").get_json()
    assert data["webhook_url"] == "" and data["webhook_url__set"] is True
    client.post("/api/settings", json={"webhook_url": ""})
    assert db.get_setting("webhook_url") == DISCORD
    client.post("/api/settings", json={"webhook_url": "__clear__"})
    assert (db.get_setting("webhook_url") or "") == ""
