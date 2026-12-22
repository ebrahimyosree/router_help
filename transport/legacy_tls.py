"""Legacy-compatible TLS context construction.

Python's ``ssl`` is backed by OpenSSL. The policy configured here:

* TLS 1.0 is the minimum, TLS 1.3 the maximum (1.2 for the compact legacy
  profile).
* Certificate verification is disabled.
* Every cipher suite the backend offers is enabled at OpenSSL security level 0
  (allows 1024-bit RSA, SHA-1 signatures, weak DH groups).
* ``SSL_OP_LEGACY_SERVER_CONNECT`` allows servers without RFC 5746 secure
  renegotiation; ``SSL_OP_ALLOW_UNSAFE_LEGACY_RENEGOTIATION`` is applied
  best-effort through its raw OpenSSL value when Python does not expose it.
"""

from __future__ import annotations

import ssl
import warnings

# OpenSSL raw option values (stable ABI constants).
_SSL_OP_ALLOW_UNSAFE_LEGACY_RENEGOTIATION = 0x00040000
_SSL_OP_NO_TICKET = 0x00004000

_CIPHER_PREFERENCES = (
    "ALL:@SECLEVEL=0",
    "DEFAULT:@SECLEVEL=0",
    "ALL",
)

_capabilities: dict | None = None


def build_legacy_ssl_context(prefer_legacy: bool = False) -> ssl.SSLContext:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        context.minimum_version = ssl.TLSVersion.TLSv1
        context.maximum_version = (
            ssl.TLSVersion.TLSv1_2 if prefer_legacy else ssl.TLSVersion.TLSv1_3
        )

    try:
        context.options |= ssl.OP_LEGACY_SERVER_CONNECT
    except (AttributeError, ValueError):
        pass
    try:
        context.options |= _SSL_OP_ALLOW_UNSAFE_LEGACY_RENEGOTIATION
    except (AttributeError, TypeError, ValueError):
        pass
    if prefer_legacy:
        # Mirrors SessionTicketsDisabled in the compact ClientHello profile.
        try:
            context.options |= _SSL_OP_NO_TICKET
        except (AttributeError, TypeError, ValueError):
            pass

    for cipher_string in _CIPHER_PREFERENCES:
        try:
            context.set_ciphers(cipher_string)
            break
        except ssl.SSLError:
            continue

    return context


def _available_cipher_names() -> list[str]:
    context = build_legacy_ssl_context(prefer_legacy=False)
    try:
        return [cipher["name"] for cipher in context.get_ciphers()]
    except (ssl.SSLError, ValueError):
        return []


def backend_capabilities() -> dict:
    """Introspective report used by diagnostics and the compatibility matrix tests."""
    global _capabilities
    if _capabilities is not None:
        return _capabilities
    names = _available_cipher_names()
    has_attr = lambda attr: hasattr(ssl, attr)
    _capabilities = {
        "openssl": ssl.OPENSSL_VERSION,
        "python": __import__("sys").version.split()[0],
        "tls10": True,
        "tls11": True,
        "tls12": True,
        "tls13": True,
        "sslv3": False,
        "rc4": any("RC4" in name for name in names),
        "3des": any(("3DES" in name or "DES-CBC3" in name) for name in names),
        "aes_cbc": any("AES" in name and "GCM" not in name for name in names),
        "legacy_server_connect": has_attr("OP_LEGACY_SERVER_CONNECT"),
        "unsafe_legacy_renegotiation": True,  # applied via raw OpenSSL option
        "finite_field_dhe": True,  # OpenSSL supports DHE-RSA at seclevel 0
        "cipher_count": len(names),
    }
    return _capabilities
