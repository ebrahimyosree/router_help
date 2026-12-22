"""Per-device session store.

Cookie jars are kept per target host so the device profile registry stays
readable and each device keeps its own session.
"""

from __future__ import annotations

import threading

from sessions.cookies import SessionCookieJar


class SessionStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jars: dict[str, SessionCookieJar] = {}

    def get_or_create(self, host_key: str, seed_huawei: bool) -> SessionCookieJar:
        with self._lock:
            jar = self._jars.get(host_key)
            if jar is None:
                jar = SessionCookieJar(seed_huawei)
                self._jars[host_key] = jar
            return jar

    def peek(self, host_key: str) -> SessionCookieJar | None:
        with self._lock:
            return self._jars.get(host_key)

    def count(self, host_key: str) -> int:
        jar = self.peek(host_key)
        return len(jar.snapshot()) if jar is not None else 0

    def clear(self) -> None:
        with self._lock:
            self._jars.clear()
