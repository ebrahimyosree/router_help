"""Concurrency slot limiter.
"""

from __future__ import annotations

import threading


class SlotLimiter:
    def __init__(self, limit: int) -> None:
        limit = max(limit, 1)
        self._cond = threading.Condition()
        self._limit = limit
        self._active = 0

    def set_limit(self, limit: int) -> None:
        limit = max(limit, 1)
        with self._cond:
            self._limit = limit
            self._cond.notify_all()

    def limit(self) -> int:
        with self._cond:
            return self._limit

    def acquire(self, cancel_event: threading.Event | None = None) -> bool:
        """Block until a slot is available or ``cancel_event`` is set."""
        with self._cond:
            while self._active >= self._limit:
                if cancel_event is not None and cancel_event.is_set():
                    return False
                self._cond.wait(timeout=0.25)
            if cancel_event is not None and cancel_event.is_set():
                return False
            self._active += 1
            return True

    def release(self) -> None:
        with self._cond:
            if self._active > 0:
                self._active -= 1
            self._cond.notify()
