"""Blocking TCP/TLS connection helpers.
"""

from __future__ import annotations

import socket

from transport.certificates import TLSInfo, extract_tls_info
from transport.legacy_tls import build_legacy_ssl_context

CONNECT_TIMEOUT = 10.0
IO_TIMEOUT = 15.0


def dial_tcp(host: str, port: int, timeout: float = CONNECT_TIMEOUT) -> socket.socket:
    sock = socket.create_connection((host, port), timeout=timeout)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock


def wrap_tls(
    raw_sock: socket.socket, prefer_legacy: bool, timeout: float = CONNECT_TIMEOUT
):
    """Wrap ``raw_sock`` in a legacy-compatible TLS client and handshake.

    Returns ``(tls_sock, handshake_error)`` where ``tls_sock`` is set only when
    the handshake succeeded.
    """
    context = build_legacy_ssl_context(prefer_legacy=prefer_legacy)
    tls_sock = context.wrap_socket(raw_sock, server_hostname=None)
    tls_sock.settimeout(timeout)
    return tls_sock


__all__ = ["CONNECT_TIMEOUT", "IO_TIMEOUT", "TLSInfo", "dial_tcp", "extract_tls_info", "wrap_tls"]
