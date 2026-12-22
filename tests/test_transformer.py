"""MIME resolution, binary safety and URL/redirect rewriting tests."""

from __future__ import annotations

from bridge.transformer import (
    get_accurate_mime_type,
    is_transformable_text,
    rewrite_redirect_location,
    rewrite_response_body,
    rewrite_response_text,
)
from transport.headers import Headers


def test_transformer_rewriting_and_binary_safety():
    source = """
        <script>
            top.location.href = 'https://192.168.1.1:443/index.asp';
            var api = "https:\\/\\/192.168.1.1\\/api";
            var proto = '//192.168.1.1/app.js';
            var hostA = '192.168.1.1';
            var hostB = "192.168.1.1:8443";
        </script>
    """
    out = rewrite_response_body(source, "192.168.1.1:8443", 8080, "localhost")
    assert "192.168.1.1" not in out
    for expected in (
        "http://localhost:8080/index.asp",
        "http:\\/\\/localhost:8080\\/api",
        "//localhost:8080/app.js",
        "'localhost:8080'",
        '"localhost:8080"',
    ):
        assert expected in out


def test_redirect_rewriting():
    assert (
        rewrite_redirect_location(
            "https://192.168.1.1:443/html/main.html", "192.168.1.1", 8080, "127.0.0.1", True
        )
        == "http://127.0.0.1:8080/html/main.html"
    )
    assert (
        rewrite_redirect_location(
            "https://idrac-r610/login.html", "192.168.0.120", 8080, "localhost", True
        )
        == "http://localhost:8080/login.html"
    )
    assert (
        rewrite_redirect_location(
            "https://support.dell.com/docs", "192.168.0.120", 8080, "localhost", True
        )
        == "https://support.dell.com/docs"
    )


def test_binary_safety_without_content_type():
    gif_bytes = b"GIF89a\x01\x00\xff\xfe"
    empty_headers = Headers()
    mime = get_accurate_mime_type("/images/logo.gif", empty_headers, gif_bytes)
    assert mime == "image/gif"
    assert not is_transformable_text("/images/logo.gif", mime, gif_bytes)

    unknown_binary = b"\x00\x01\x02\xff192.168"
    assert not is_transformable_text(
        "/download/fw", "text/html; charset=utf-8", unknown_binary
    )

    res_mime = get_accurate_mime_type(
        "/lang/footer.res", empty_headers, b"var x=1;"
    )
    assert res_mime == "application/javascript; charset=utf-8"


def test_upstream_charset_is_preserved_for_text():
    headers = Headers([("Content-Type", "text/html; charset=windows-1256")])
    assert (
        get_accurate_mime_type("/index.html", headers, b"<html></html>")
        == "text/html; charset=windows-1256"
    )


def test_host_boundary_rewriting():
    source = (
        '<a href="http://192.168.1.1/ok">ok</a>'
        '<a href="http://192.168.1.10/trap">trap</a>'
        '<script>var a="https:\\/\\/192.168.1.1\\/api";'
        'var b="https:\\/\\/192.168.1.1.evil.com\\/x";'
        "var c='//192.168.1.1-bad/x';</script>"
    )
    rewritten = rewrite_response_body(source, "192.168.1.1", 8080, "localhost")
    for must_stay in (
        "http://192.168.1.10/trap",
        "https:\\/\\/192.168.1.1.evil.com\\/x",
        "//192.168.1.1-bad/x",
        "http://localhost:8080/ok",
        "http:\\/\\/localhost:8080\\/api",
    ):
        assert must_stay in rewritten

    assert (
        rewrite_redirect_location(
            "https://127.0.0.10/trap", "127.0.0.1", 8080, "localhost", False
        )
        == "https://127.0.0.10/trap"
    )
    assert (
        rewrite_redirect_location(
            "https://192.168.1.1@evil.com/trap", "192.168.1.1", 8080, "localhost", False
        )
        == "https://192.168.1.1@evil.com/trap"
    )


def test_byte_safe_rewrite_preserves_non_utf8_bytes():
    # windows-1256 Arabic bytes plus an ASCII device URL.
    payload = b"\xc7\xe1\xd1\xe6\xca\xd1 http://192.168.1.1/admin"
    out = rewrite_response_text(payload, "192.168.1.1", 8080, "localhost")
    assert out.startswith(b"\xc7\xe1\xd1\xe6\xca\xd1 ")
    assert b"http://localhost:8080/admin" in out
