"""The state of one background job that is started and stopped from the UI."""

import threading

from .log import caught


class Job:
    """Progress fields, plus a stop flag of its own for each run.

    "running" is what the pages see and the stop flag is what the job reads:
    when they were one value, a run could overwrite a stop with its own
    "running". Only start() sets "running" and only the runner clears it, so
    it stays true until the job has really ended, however it ends.
    """

    def __init__(self, **state):
        self._state = {"running": False, **state}
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def set(self, **kw):
        with self._lock:
            self._state.update(kw)

    def add(self, key, n=1):
        with self._lock:
            self._state[key] += n

    def get_state(self):
        with self._lock:
            return dict(self._state)

    def start(self, target, *, failed, name=None, before=None, **initial):
        """Run target(stop_event) in a daemon thread. False if one is running.

        *failed* is what's logged when the run raises, *before* is called once
        the run is claimed and before its thread starts.
        """
        with self._lock:
            if self._state["running"]:
                return False
            stop = self._stop = threading.Event()
            self._state.update(initial, running=True)

        def runner():
            try:
                target(stop)
            except Exception as exc:  # noqa: BLE001 - never kill the thread
                caught(failed)
                self.set(message=f"Failed: {exc}")
            finally:
                self._finish()

        try:
            if before:
                before()
            threading.Thread(target=runner, daemon=True, name=name).start()
        except Exception:
            self._finish()
            raise
        return True

    def _finish(self):
        with self._lock:
            self._state["running"] = False
            if "current" in self._state:
                self._state["current"] = ""

    def stop(self, **kw):
        """Ask the current run to stop, setting *kw* with it. False if idle."""
        with self._lock:
            if not self._state["running"]:
                return False
            self._stop.set()
            self._state.update(kw)
        return True
