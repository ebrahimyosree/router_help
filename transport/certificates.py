"""TLS telemetry extraction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from devices.models import Endpoint

try:  # optional dependency: only used for diagnostic details
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import dsa, ec, rsa
    from cryptography.x509.oid import NameOID

    _CRYPTOGRAPHY = True
except ImportError:  # pragma: no cover - exercised only without the dependency
    _CRYPTOGRAPHY = False


# Common OpenSSL suite names mapped to their standard IANA names.
_IANA_NAMES = {
    "AES128-SHA": "TLS_RSA_WITH_AES_128_CBC_SHA",
    "AES256-SHA": "TLS_RSA_WITH_AES_256_CBC_SHA",
    "AES128-SHA256": "TLS_RSA_WITH_AES_128_CBC_SHA256",
    "AES256-SHA256": "TLS_RSA_WITH_AES_256_CBC_SHA256",
    "AES128-GCM-SHA256": "TLS_RSA_WITH_AES_128_GCM_SHA256",
    "AES256-GCM-SHA384": "TLS_RSA_WITH_AES_256_GCM_SHA384",
    "DES-CBC3-SHA": "TLS_RSA_WITH_3DES_EDE_CBC_SHA",
    "RC4-SHA": "TLS_RSA_WITH_RC4_128_SHA",
    "RC4-MD5": "TLS_RSA_WITH_RC4_128_MD5",
    "ECDHE-RSA-AES128-SHA": "TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA",
    "ECDHE-RSA-AES256-SHA": "TLS_ECDHE_RSA_WITH_AES_256_CBC_SHA",
    "ECDHE-RSA-AES128-GCM-SHA256": "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256",
    "ECDHE-RSA-AES256-GCM-SHA384": "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384",
    "DHE-RSA-AES128-SHA": "TLS_DHE_RSA_WITH_AES_128_CBC_SHA",
    "DHE-RSA-AES256-SHA": "TLS_DHE_RSA_WITH_AES_256_CBC_SHA",
    "DHE-RSA-AES128-GCM-SHA256": "TLS_DHE_RSA_WITH_AES_128_GCM_SHA256",
}


@dataclass
class TLSInfo:
    transport: str = "Idle"
    protocol: str = "—"
    cipher_suite: str = ""
    peer_subject: str = ""
    peer_key_bits: str = ""
    cert_not_before: str = ""
    cert_not_after: str = ""
    cert_expired: bool = False
    target: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return {
            "transport": self.transport,
            "protocol": self.protocol,
            "cipherSuite": self.cipher_suite,
            "peerSubject": self.peer_subject,
            "peerKeyBits": self.peer_key_bits,
            "certNotBefore": self.cert_not_before,
            "certNotAfter": self.cert_not_after,
            "certExpired": self.cert_expired,
            "target": self.target,
            "updatedAt": self.updated_at,
        }


def tls_version_name(version: str | None) -> str:
    return {
        "TLSv1.3": "TLS 1.3",
        "TLSv1.2": "TLS 1.2",
        "TLSv1.1": "TLS 1.1",
        "TLSv1": "TLS 1.0",
        "SSLv3": "SSLv3",
        "SSLv2": "SSLv2",
    }.get(version or "", version or "0x0000")


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _parse_certificate(der: bytes) -> dict:
    details = {
        "peer_subject": "",
        "peer_key_bits": "",
        "cert_not_before": "",
        "cert_not_after": "",
        "cert_expired": False,
    }
    if not der or not _CRYPTOGRAPHY:
        return details
    try:
        cert = x509.load_der_x509_certificate(der)
    except ValueError:
        return details

    common_names = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    subject = common_names[0].value if common_names else ""
    if not subject:
        subject = cert.subject.rfc4514_string()
    if not subject:
        subject = "(self-signed / blank subject)"
    details["peer_subject"] = subject

    try:
        not_before = cert.not_valid_before_utc
        not_after = cert.not_valid_after_utc
    except AttributeError:  # cryptography < 42
        not_before = cert.not_valid_before.replace(tzinfo=UTC)
        not_after = cert.not_valid_after.replace(tzinfo=UTC)
    details["cert_not_before"] = not_before.strftime("%Y-%m-%d")
    details["cert_not_after"] = not_after.strftime("%Y-%m-%d")
    now = datetime.now(UTC)
    details["cert_expired"] = now > not_after or now < not_before

    try:
        public_key = cert.public_key()
        if isinstance(public_key, rsa.RSAPublicKey):
            details["peer_key_bits"] = f"{public_key.key_size}-bit RSA"
        elif isinstance(public_key, ec.EllipticCurvePublicKey):
            details["peer_key_bits"] = f"{public_key.curve.key_size}-bit ECDSA"
        elif isinstance(public_key, dsa.DSAPublicKey):
            details["peer_key_bits"] = f"{public_key.key_size}-bit DSA"
        else:
            details["peer_key_bits"] = type(public_key).__name__
    except Exception:  # pragma: no cover - malformed public key
        pass
    return details


def extract_tls_info(sock, endpoint: Endpoint) -> TLSInfo:
    cipher = sock.cipher() or ("", "", 0)
    cipher_name = cipher[0] or ""
    info = TLSInfo(
        transport="HTTPS",
        protocol=tls_version_name(sock.version()),
        cipher_suite=_IANA_NAMES.get(cipher_name, cipher_name),
        target=endpoint.url,
        updated_at=_now(),
    )
    try:
        der = sock.getpeercert(binary_form=True)
    except (ValueError, OSError):
        der = None
    for key, value in _parse_certificate(der or b"").items():
        setattr(info, key, value)
    return info


def plain_http_info(endpoint: Endpoint) -> TLSInfo:
    return TLSInfo(
        transport="Plain HTTP",
        protocol="HTTP/1.x (No TLS)",
        target=endpoint.url,
        updated_at=_now(),
    )
