"""Opener tab lifetime.
"""

from __future__ import annotations

import threading

OPENER_STARTUP_TIMEOUT = 30.0
TAB_RECONNECT_GRACE = 4.0


class TabLifetime:
    def __init__(self, startup_timeout: float, request_stop) -> None:
        self._lock = threading.Lock()
        self._tabs = 0
        self._timer: threading.Timer | None = None
        self._closing = False
        self._request_stop = request_stop
        if startup_timeout and startup_timeout > 0:
            with self._lock:
                self._schedule_stop(startup_timeout)

    def connect(self):
        with self._lock:
            if self._closing:
                return lambda: None
            self._cancel_timer()
            self._tabs += 1
        return self._disconnect

    def _disconnect(self) -> None:
        with self._lock:
            self._tabs -= 1
            if self._tabs == 0 and not self._closing:
                self._schedule_stop(TAB_RECONNECT_GRACE)

    def _schedule_stop(self, delay: float) -> None:
        self._cancel_timer()
        timer: threading.Timer | None = None

        def fire() -> None:
            with self._lock:
                if self._timer is not timer:
                    return
                self._timer = None
                self._closing = True
                self._request_stop()

        timer = threading.Timer(delay, fire)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def close(self) -> None:
        with self._lock:
            self._closing = True
            self._cancel_timer()
