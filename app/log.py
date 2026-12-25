"""Logging for the whole app: one line per message on stderr (``docker logs``).

``setup()`` configures the root logger once; the level comes from
``SMT_LOG_LEVEL`` (default INFO).

``caught()`` is for the many places that catch an exception and carry on --
a source that's down mustn't stop a scan or a page -- so the failure is at
least written down. Call it inside the ``except`` block. It logs a warning
with the traceback, or a debug line for failures that are expected (a file
that won't parse, a lookup that just misses). The same failure from the same
spot is logged in full once per ``_QUIET_FOR`` seconds, then only at debug
level until that's up: with Navidrome down, every track on a page fails the
same way, and one traceback says it all.

Everything written through the root handler is passed through
``redact.redact``, tracebacks included.
"""

import logging
import os
import sys
import threading
import time
import traceback

from .redact import redact

_QUIET_FOR = 300
_last = {}
_lock = threading.Lock()
_configured = False


class _Redact(logging.Filter):
    """The safety net: mask secrets in whatever reaches the handler."""

    def filter(self, record):
        try:
            record.msg, record.args = redact(record.getMessage()), None
            if record.exc_info and record.exc_info[0]:
                # The formatter prints exc_text when it's already filled in.
                record.exc_text = redact(
                    "".join(traceback.format_exception(*record.exc_info)).rstrip())
        except Exception:  # noqa: BLE001, S110 - logging must not fail
            pass
        return True


def setup():
    global _configured
    if _configured:
        return
    _configured = True
    level = (os.environ.get("SMT_LOG_LEVEL") or "INFO").upper()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s.%(funcName)s:%(lineno)d %(message)s",
        "%Y-%m-%d %H:%M:%S",
    ))
    handler.addFilter(_Redact())
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level, logging.INFO))
    # Per-request lines from the HTTP libraries say nothing useful at INFO.
    for noisy in ("urllib3", "requests", "werkzeug"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def caught(what="error", *, expected=False):
    """Log the exception being handled (call from an ``except`` block)."""
    frame = sys._getframe(1)
    name = frame.f_globals.get("__name__", "app")
    logger = logging.getLogger(name)
    exc = sys.exc_info()[1]
    if expected:
        logger.debug("%s: %s", what, redact(repr(exc)), stacklevel=2)
        return
    key = (name, frame.f_lineno, type(exc))
    now = time.monotonic()
    with _lock:
        loud = now - _last.get(key, -_QUIET_FOR) >= _QUIET_FOR
        if loud:
            _last[key] = now
    if loud:
        logger.warning("%s: %s", what, redact(repr(exc)), exc_info=True, stacklevel=2)
    else:
        logger.debug("%s (again): %s", what, redact(repr(exc)), stacklevel=2)
