"""Loopback Host/Origin allowlists and canonical opener URLs.
"""

from __future__ import annotations

CANONICAL_OPENER_HOST = "localhost"


def is_allowed_loopback_host(host_header: str | None, port: int) -> bool:
    if port <= 0 or host_header is None:
        return False
    port_str = str(port)
    value = host_header
    return (
        value.lower() == f"localhost:{port_str}".lower()
        or value == f"127.0.0.1:{port_str}"
        or value == f"[::1]:{port_str}"
    )


def is_allowed_loopback_origin(origin: str | None, port: int) -> bool:
    if port <= 0 or not origin:
        return False
    port_str = str(port)
    value = origin.lower()
    return value in (
        f"http://localhost:{port_str}",
        f"http://127.0.0.1:{port_str}",
        f"http://[::1]:{port_str}",
    )


def canonical_loopback_host(host_header: str | None) -> str:
    trimmed = (host_header or "").strip()
    if not trimmed:
        return CANONICAL_OPENER_HOST
    host = trimmed
    if trimmed.startswith("["):
        idx = trimmed.find("]")
        if idx >= 0:
            host = trimmed[: idx + 1]
    else:
        # SplitHostPort equivalent: only strip a numeric trailing port.
        if ":" in trimmed:
            candidate, _, port = trimmed.rpartition(":")
            if port.isdigit():
                host = candidate
    lowered = host.lower()
    if lowered == CANONICAL_OPENER_HOST:
        return CANONICAL_OPENER_HOST
    if lowered in ("127.0.0.1", "[::1]"):
        return host
    return CANONICAL_OPENER_HOST


def opener_url(host_header: str | None, port: int, query: str = "") -> str:
    address = f"http://{canonical_loopback_host(host_header)}:{port}/_bridge"
    if query:
        address += "?" + query
    return address
