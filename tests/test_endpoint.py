"""Endpoint parsing, target validation and redaction tests."""

from __future__ import annotations

import pytest

from devices.models import (
    TargetValidationError,
    is_loopback_or_unspecified_host,
    parse_endpoint,
    redact_query,
    validate_target,
)

PARSE_CASES = [
    # input, host, port, tls, explicit, authority, dial
    ("", "192.168.1.1", 443, True, False, "192.168.1.1", ("192.168.1.1", 443)),
    ("192.168.1.1", "192.168.1.1", 443, True, False, "192.168.1.1", ("192.168.1.1", 443)),
    ("http://192.168.1.1", "192.168.1.1", 80, False, True, "192.168.1.1", ("192.168.1.1", 80)),
    ("https://192.168.1.1:80/login", "192.168.1.1", 80, True, True, "192.168.1.1:80", ("192.168.1.1", 80)),
    ("192.168.0.120:8443/index.html", "192.168.0.120", 8443, True, True, "192.168.0.120:8443", ("192.168.0.120", 8443)),
    ("10.0.0.1:80", "10.0.0.1", 80, False, True, "10.0.0.1", ("10.0.0.1", 80)),
    ("[fe80::1]:8443", "[fe80::1]", 8443, True, True, "[fe80::1]:8443", ("fe80::1", 8443)),
    ("::1", "[::1]", 443, True, False, "[::1]", ("::1", 443)),
]


@pytest.mark.parametrize(
    "raw,host,port,tls,explicit,authority,dial", PARSE_CASES
)
def test_parse_endpoint(raw, host, port, tls, explicit, authority, dial):
    endpoint = parse_endpoint(raw)
    assert (endpoint.host, endpoint.port, endpoint.use_tls, endpoint.explicit_port_or_scheme) == (
        host,
        port,
        tls,
        explicit,
    )
    assert endpoint.authority == authority
    assert endpoint.dial_address == dial


VALID_TARGETS = [
    "192.168.1.1",
    " 192.168.1.1 ",
    "192.168.0.120:8443",
    "http://192.168.1.1",
    "https://192.168.1.1:80/login",
    "HTTP://10.0.0.1:8080/index.html",
    "[fe80::1]:8443",
    "::1",
    "idrac-r610",
    "router.local:8443",
]

INVALID_TARGETS = [
    "",
    "   ",
    "bad host",
    "192.168.1.1\r\n",
    "192.168.1.1\n",
    "192.168.1.1\t",
    "192.168.1.1\x00",
    "javascript:alert(1)",
    "file:///etc/passwd",
    "ftp://192.168.1.1",
    "user@192.168.1.1",
    "http://user@192.168.1.1/",
    "<script>192.168.1.1</script>",
    '"192.168.1.1"',
    "'192.168.1.1'",
    "192.168.1.1?token=1",
    "192.168.1.1#frag",
    "192.168.1.1:0",
    "192.168.1.1:70000",
    "192.168.1.1:abc",
    "192.168.1.1:+80",
    "192.168.1.1:",
    "999.999.999.999",
    "192.168.1",
    ":8080",
    "http:///login",
    "-bad.local",
    "bad-.local",
    "bad..local",
    "[::1]:0",
    "[::1]:70000",
    "[not-ipv6]",
    "[192.168.1.1]",
]


@pytest.mark.parametrize("raw", VALID_TARGETS)
def test_validate_target_accepts(raw):
    validate_target(raw)


@pytest.mark.parametrize("raw", INVALID_TARGETS)
def test_validate_target_rejects(raw):
    with pytest.raises(TargetValidationError):
        validate_target(raw)


def test_loopback_detection():
    assert is_loopback_or_unspecified_host("localhost")
    assert is_loopback_or_unspecified_host("app.localhost")
    assert is_loopback_or_unspecified_host("127.0.0.1")
    assert is_loopback_or_unspecified_host("127.0.0.2")
    assert is_loopback_or_unspecified_host("[::1]")
    assert is_loopback_or_unspecified_host("0.0.0.0")
    assert is_loopback_or_unspecified_host("::")
    assert not is_loopback_or_unspecified_host("192.168.1.1")
    assert not is_loopback_or_unspecified_host("router.local")


def test_redact_query():
    assert redact_query("/login?user=admin&pass=secret") == "/login?<redacted>"
    assert (
        redact_query("https://192.168.1.1/done?sid=123#frag")
        == "https://192.168.1.1/done?<redacted>"
    )
    assert redact_query("/html/main.html") == "/html/main.html"
