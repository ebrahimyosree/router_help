"""Server-side cookie jar and Set-Cookie sanitization tests."""

from __future__ import annotations

from sessions.cookies import (
    HUAWEI_INITIAL_COOKIES,
    SessionCookieJar,
    clean_set_cookie_header,
)


def test_session_cookie_jar_and_sanitization():
    jar = SessionCookieJar(seed_huawei=True)
    assert "FirstMenu=Admin_0" in jar.get_merged_cookie_header("")

    jar.save_cookies_from_headers(
        [
            "SessionID=tok123; Path=/; Secure; HttpOnly",
            "Language=ar; Path=/",
        ]
    )

    merged = jar.get_merged_cookie_header("BrowserExtra=abc; FirstMenu=Custom")
    assert "SessionID=tok123" in merged
    assert "Language=ar" in merged
    assert "BrowserExtra=abc" in merged
    assert "FirstMenu=Custom" in merged  # browser value wins on collision

    jar.save_cookies_from_headers(
        ["SessionID=deleted; Path=/", "Language=ar; Max-Age=0; Path=/"]
    )
    snapshot = jar.snapshot()
    assert "SessionID" not in snapshot
    assert "Language" not in snapshot

    evicted = jar.clear()
    assert evicted
    assert jar.snapshot()["FirstMenu"] == "Admin_0"

    cleaned = clean_set_cookie_header(
        "SID=xyz; Domain=192.168.1.1; Secure; SameSite=None"
    )
    lowered = cleaned.lower()
    assert "domain=" not in lowered
    assert "; secure" not in lowered
    assert "SameSite=Lax" in cleaned
    assert "Path=/" in cleaned


def test_seed_toggle_adds_and_removes_defaults():
    jar = SessionCookieJar(seed_huawei=False)
    assert jar.snapshot() == {}
    jar.set_seed_huawei(True)
    assert jar.snapshot() == dict(HUAWEI_INITIAL_COOKIES)
    jar.save_cookies_from_headers(["FirstMenu=Custom"])
    jar.set_seed_huawei(False)
    # A user-modified value is kept; untouched defaults are removed.
    assert jar.snapshot()["FirstMenu"] == "Custom"
    assert "SecondMenu" not in jar.snapshot()


def test_merged_header_is_sorted_and_deterministic():
    jar = SessionCookieJar()
    jar.save_cookies_from_headers(["b=2", "a=1"])
    header = jar.get_merged_cookie_header("c=3")
    assert header == "a=1; b=2; c=3"
