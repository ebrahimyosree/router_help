"""Server-side session cookie jar.
"""

from __future__ import annotations

import re
import threading

HUAWEI_INITIAL_COOKIES: dict[str, str] = {
    "FirstMenu": "Admin_0",
    "SecondMenu": "Admin_0_0",
    "ThirdMenu": "Admin_0_0_0",
    "Language": "en",
}

_MAX_AGE_ZERO_RE = re.compile(r"(?i);\s*max-age\s*=\s*(?:0|-\d+)\b")
_DOMAIN_ATTR_RE = re.compile(r"(?i);\s*domain=[^;]+")
_SECURE_ATTR_RE = re.compile(r"(?i);\s*secure\b")
_SAME_SITE_RE = re.compile(r"(?i);\s*samesite=none\b")
_PATH_ATTR_RE = re.compile(r"(?i)(?:^|;)\s*path=")


class SessionCookieJar:
    """Per-device cookie jar mirrored into the upstream Cookie header."""

    def __init__(self, seed_huawei: bool = False) -> None:
        self._lock = threading.RLock()
        self._cookies: dict[str, str] = {}
        self._known_keys: set[str] = set()
        self._seed_huawei = seed_huawei
        self._apply_seed_locked()

    def _apply_seed_locked(self) -> None:
        if not self._seed_huawei:
            return
        for key, value in HUAWEI_INITIAL_COOKIES.items():
            self._cookies[key] = value
            self._known_keys.add(key)

    def set_seed_huawei(self, enabled: bool) -> None:
        with self._lock:
            self._seed_huawei = enabled
            if enabled:
                for key, value in HUAWEI_INITIAL_COOKIES.items():
                    if key not in self._cookies:
                        self._cookies[key] = value
                    self._known_keys.add(key)
            else:
                for key, value in HUAWEI_INITIAL_COOKIES.items():
                    if self._cookies.get(key) == value:
                        del self._cookies[key]

    def save_cookies_from_headers(self, set_cookie_headers: list[str]) -> bool:
        if not set_cookie_headers:
            return False
        saved = False
        with self._lock:
            for header in set_cookie_headers:
                main_part = header.split(";", 1)[0].strip()
                eq = main_part.find("=")
                if eq <= 0:
                    continue
                key = main_part[:eq].strip()
                value = main_part[eq + 1 :].strip()
                if not key:
                    continue
                self._known_keys.add(key)
                is_expired = _MAX_AGE_ZERO_RE.search(header) is not None
                if is_expired or value == "" or value.lower() == "deleted":
                    self._cookies.pop(key, None)
                    continue
                self._cookies[key] = value
                saved = True
        return saved

    def get_merged_cookie_header(self, incoming_browser_cookies: str) -> str:
        with self._lock:
            merged = dict(self._cookies)
        if incoming_browser_cookies and incoming_browser_cookies.strip():
            for part in incoming_browser_cookies.split(";"):
                eq = part.find("=")
                if eq <= 0:
                    continue
                key = part[:eq].strip()
                value = part[eq + 1 :].strip()
                if key:
                    merged[key] = value
        if not merged:
            return ""
        return "; ".join(f"{key}={merged[key]}" for key in sorted(merged))

    def snapshot(self) -> dict[str, str]:
        with self._lock:
            return dict(self._cookies)

    def clear(self) -> list[str]:
        with self._lock:
            evicted = sorted(self._known_keys)
            self._cookies = {}
            self._apply_seed_locked()
            return evicted


def clean_set_cookie_header(cookie_header: str) -> str:
    """Strip Secure/Domain/SameSite=None flags that break plain-HTTP localhost."""
    cleaned = _DOMAIN_ATTR_RE.sub("", cookie_header)
    cleaned = _SECURE_ATTR_RE.sub("", cleaned)
    cleaned = _SAME_SITE_RE.sub("; SameSite=Lax", cleaned)
    cleaned = cleaned.strip()
    if not cleaned:
        return ""
    if not _PATH_ATTR_RE.search(cleaned):
        cleaned += "; Path=/"
    return cleaned
