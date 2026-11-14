"""Step 3 of the audit: failures are logged, API errors come back as JSON."""
import logging

from app import log


def test_caught_logs_warning_once_then_quiet(caplog):
    caplog.set_level(logging.DEBUG)

    def fail():
        try:
            raise ConnectionError("navidrome down")
        except Exception:
            log.caught("library lookup failed")

    fail()
    fail()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and warnings[0].exc_info
    assert "navidrome down" in warnings[0].getMessage()
    assert any(r.levelno == logging.DEBUG and "again" in r.getMessage() for r in caplog.records)


def test_caught_expected_is_debug(caplog):
    caplog.set_level(logging.DEBUG)
    try:
        raise ValueError("bad tag")
    except Exception:
        log.caught("tag read", expected=True)
    assert [r.levelno for r in caplog.records] == [logging.DEBUG]


def test_api_error_is_json_500_and_logged(client, monkeypatch, caplog):
    from app import main

    def boom():
        raise RuntimeError("kaput")

    monkeypatch.setattr(main.db, "get_all_settings", boom)
    main.app.config["PROPAGATE_EXCEPTIONS"] = False
    try:
        resp = client.get("/api/settings")
    finally:
        main.app.config["PROPAGATE_EXCEPTIONS"] = None
    assert resp.status_code == 500 and resp.get_json() == {"error": "internal error"}
    assert any("kaput" in (r.exc_text or "") or r.exc_info for r in caplog.records)


def test_not_found_still_404(client):
    assert client.get("/api/nope-not-here").status_code == 404
