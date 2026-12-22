"""TLS compatibility evidence for docs/TLS_SUPPORT.md.

Each supported protocol is exercised end-to-end through the real upstream
client against a local TLS test server. Backend-limited algorithms are
skipped with an explicit reason instead of being claimed.
"""

from __future__ import annotations

import ssl

import pytest

from devices.profiles import find_preset
from tests.conftest import (
    MockDevice,
    make_certificate,
    make_handler,
    server_context,
)
from transport.client import UpstreamClient
from transport.http_wire import UpstreamRequest
from transport.legacy_tls import backend_capabilities, build_legacy_ssl_context


def ok_handler(handler):
    body = b"tls-ok"
    handler.send_response(200)
    handler.send_header("Content-Type", "text/plain")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def fetch(port: int):
    client = UpstreamClient(4, None)
    response, endpoint = client.send_request(
        f"https://127.0.0.1:{port}",
        find_preset("auto"),
        UpstreamRequest(method="GET", path="/"),
        "",
    )
    return response, client.last_tls_info()


def test_context_policy():
    modern = build_legacy_ssl_context(prefer_legacy=False)
    assert modern.minimum_version == ssl.TLSVersion.TLSv1
    assert modern.maximum_version == ssl.TLSVersion.TLSv1_3
    assert modern.verify_mode == ssl.CERT_NONE
    assert modern.check_hostname is False
    assert modern.options & ssl.OP_LEGACY_SERVER_CONNECT
    assert modern.options & 0x00040000  # SSL_OP_ALLOW_UNSAFE_LEGACY_RENEGOTIATION

    legacy = build_legacy_ssl_context(prefer_legacy=True)
    assert legacy.maximum_version == ssl.TLSVersion.TLSv1_2


@pytest.mark.parametrize(
    "version,expected_name,ciphers",
    [
        (ssl.TLSVersion.TLSv1, "TLS 1.0", "AES128-SHA:@SECLEVEL=0"),
        (ssl.TLSVersion.TLSv1_1, "TLS 1.1", "AES128-SHA:@SECLEVEL=0"),
        (ssl.TLSVersion.TLSv1_2, "TLS 1.2", "AES128-SHA:@SECLEVEL=0"),
        (ssl.TLSVersion.TLSv1_3, "TLS 1.3", "ALL:@SECLEVEL=0"),
    ],
    ids=["TLS1.0", "TLS1.1", "TLS1.2", "TLS1.3"],
)
def test_tls_protocol_handshake(version, expected_name, ciphers, cert_pair):
    cert_path, key_path = cert_pair
    context = server_context(cert_path, key_path, version, version, ciphers)
    device = MockDevice(make_handler({("GET", "/"): ok_handler}), tls_context=context)
    try:
        response, info = fetch(device.port)
        assert response.body == b"tls-ok"
        assert info.protocol == expected_name
        assert info.transport == "HTTPS"
    finally:
        device.close()


def test_1024_bit_rsa_certificate(tmp_path):
    cert_path, key_path = make_certificate(tmp_path, key_size=1024, serial=7)
    context = server_context(
        cert_path,
        key_path,
        ssl.TLSVersion.TLSv1_2,
        ssl.TLSVersion.TLSv1_2,
        "AES128-SHA:@SECLEVEL=0",
    )
    device = MockDevice(make_handler({("GET", "/"): ok_handler}), tls_context=context)
    try:
        response, info = fetch(device.port)
        assert response.body == b"tls-ok"
        assert "1024-bit RSA" in info.peer_key_bits
    finally:
        device.close()


def test_sha1_signed_certificate(tmp_path):
    from tests.conftest import make_certificate_openssl

    cert_path, key_path = make_certificate_openssl(tmp_path, digest="sha1")
    if cert_path is None:
        pytest.skip("openssl CLI is unavailable for SHA-1 certificate generation")
    context = server_context(
        cert_path,
        key_path,
        ssl.TLSVersion.TLSv1_2,
        ssl.TLSVersion.TLSv1_2,
        "AES128-SHA:@SECLEVEL=0",
    )
    device = MockDevice(make_handler({("GET", "/"): ok_handler}), tls_context=context)
    try:
        response, _ = fetch(device.port)
        assert response.body == b"tls-ok"
    finally:
        device.close()


def test_self_signed_and_expired_certificates_accepted(tmp_path):
    # Certificate verification is intentionally disabled.
    cert_path, key_path = make_certificate(tmp_path, serial=9)
    context = server_context(
        cert_path,
        key_path,
        ssl.TLSVersion.TLSv1_2,
        ssl.TLSVersion.TLSv1_2,
        "AES128-SHA:@SECLEVEL=0",
    )
    device = MockDevice(make_handler({("GET", "/"): ok_handler}), tls_context=context)
    try:
        response, info = fetch(device.port)
        assert response.body == b"tls-ok"
        assert info.peer_subject == "127.0.0.1"
    finally:
        device.close()


def test_sslv3_is_not_supported():
    capabilities = backend_capabilities()
    assert capabilities["sslv3"] is False
    context = build_legacy_ssl_context()
    assert context.minimum_version >= ssl.TLSVersion.TLSv1


def test_legacy_cipher_3des(cert_pair):
    capabilities = backend_capabilities()
    if not capabilities["3des"]:
        pytest.skip(
            "3DES is not provided by this OpenSSL build "
            f"({capabilities['openssl']}); documented in docs/TLS_SUPPORT.md"
        )
    cert_path, key_path = cert_pair
    context = server_context(
        cert_path,
        key_path,
        ssl.TLSVersion.TLSv1_2,
        ssl.TLSVersion.TLSv1_2,
        "DES-CBC3-SHA:@SECLEVEL=0",
    )
    device = MockDevice(make_handler({("GET", "/"): ok_handler}), tls_context=context)
    try:
        response, info = fetch(device.port)
        assert response.body == b"tls-ok"
        assert "3DES" in info.cipher_suite or "3DES" in str(info.cipher_suite)
    finally:
        device.close()


def test_legacy_cipher_rc4(cert_pair):
    capabilities = backend_capabilities()
    if not capabilities["rc4"]:
        pytest.skip(
            "RC4 is not provided by this OpenSSL build "
            f"({capabilities['openssl']}); documented in docs/TLS_SUPPORT.md"
        )
    cert_path, key_path = cert_pair
    context = server_context(
        cert_path,
        key_path,
        ssl.TLSVersion.TLSv1_2,
        ssl.TLSVersion.TLSv1_2,
        "RC4-SHA:@SECLEVEL=0",
    )
    device = MockDevice(make_handler({("GET", "/"): ok_handler}), tls_context=context)
    try:
        response, _ = fetch(device.port)
        assert response.body == b"tls-ok"
    finally:
        device.close()


def test_finite_field_dhe_capability_is_reported_honestly():
    context = build_legacy_ssl_context()
    names = [cipher["name"] for cipher in context.get_ciphers()]
    has_dhe = any(name.startswith("DHE-RSA") for name in names)
    capabilities = backend_capabilities()
    assert capabilities["finite_field_dhe"] == has_dhe
    # DHE-RSA handshakes need server DH parameters; the backend can offer
    # them, but no end-to-end fixture is included (see docs/TLS_SUPPORT.md).
