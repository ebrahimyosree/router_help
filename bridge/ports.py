"""Port allocation, dual-stack loopback binding and instance discovery.
"""

from __future__ import annotations

import errno
import http.client
import socket
import sys

MAX_PORT_ATTEMPTS = 10
MAX_CONTROL_PORT_ATTEMPTS = 20
CONTROL_PORT_OFFSET = 100
PING_PATH = "/_bridge/api/ping"
REQUESTED_PORT_FIELD = "X-Legacy-Router-Requested-Port"
CONTROL_PORT_FIELD = "X-Legacy-Router-Control-Port"
LEGACY_PROBE_PATH = "/html/ajaxref/updatachallangeajax.asp"


class NoAvailablePortError(OSError):
    pass


def valid_proxy_port(port: int) -> int:
    if port < 1 or port > 65535:
        return 8080
    return port


def _bind_listener(family: int, address: tuple) -> socket.socket:
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform != "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(address)
        sock.listen(128)
        return sock
    except OSError:
        sock.close()
        raise


def is_ipv6_unavailable(error: OSError) -> bool:
    if error is None:
        return False
    if error.errno is not None and error.errno in (
        errno.EADDRNOTAVAIL,
        errno.EAFNOSUPPORT,
        errno.EPROTONOSUPPORT,
    ):
        return True
    winerror = getattr(error, "winerror", None)
    if winerror in (10043, 10047, 10049):
        return True
    message = str(error).lower()
    return any(
        marker in message
        for marker in (
            "address family not supported",
            "cannot assign requested address",
            "requested address is not valid",
            "protocol not supported",
        )
    )


def listen_dual_loopback(port: int) -> tuple[list[socket.socket], int]:
    """Bind 127.0.0.1 and, when available, [::1] on the same port."""
    if port == 0:
        last_error: OSError | None = None
        for _ in range(10):
            sock4 = _bind_listener(socket.AF_INET, ("127.0.0.1", 0))
            bound = sock4.getsockname()[1]
            try:
                sock6 = _bind_listener(socket.AF_INET6, ("::1", bound))
            except OSError as error:
                if is_ipv6_unavailable(error):
                    return [sock4], bound
                sock4.close()
                last_error = error
                continue
            return [sock4, sock6], bound
        raise last_error or OSError("could not bind an ephemeral loopback port")

    sock4 = _bind_listener(socket.AF_INET, ("127.0.0.1", port))
    try:
        sock6 = _bind_listener(socket.AF_INET6, ("::1", port))
    except OSError as error:
        if is_ipv6_unavailable(error):
            return [sock4], port
        sock4.close()
        raise
    return [sock4, sock6], port


def close_sockets(sockets: list[socket.socket]) -> None:
    for sock in sockets:
        try:
            sock.close()
        except OSError:
            pass


def _probe(port: int, path: str, timeout: float = 0.35):
    for host in ("127.0.0.1", "::1"):
        connection = None
        try:
            connection = http.client.HTTPConnection(host, port, timeout=timeout)
            connection.request("GET", path, headers={"Connection": "close"})
            response = connection.getresponse()
            headers = response.headers
            control_raw = headers.get(CONTROL_PORT_FIELD)
            control = 0
            if control_raw and control_raw.isdigit():
                candidate = int(control_raw)
                if 1 <= candidate <= 65535:
                    control = candidate
            return (
                headers.get("X-Legacy-Router-Proxy") == "1",
                headers.get(REQUESTED_PORT_FIELD) or "",
                control,
            )
        except (OSError, http.client.HTTPException, ValueError):
            continue
        finally:
            if connection is not None:
                try:
                    connection.close()
                except OSError:
                    pass
    return False, "", 0


def is_existing_proxy(
    port: int, requested_port: int, allow_legacy: bool
) -> tuple[bool, int]:
    found, original_port, control_port = _probe(port, PING_PATH)
    if found:
        matched = (
            port == requested_port
            or original_port == str(requested_port)
            or (allow_legacy and original_port == "")
        )
        return matched, control_port
    if port == requested_port:
        # Older Node.js launches identify themselves on the router polling endpoint.
        legacy_found, _, _ = _probe(port, LEGACY_PROBE_PATH)
        return legacy_found, 0
    return False, 0


def listen_with_fallback(
    start_port: int,
) -> tuple[list[socket.socket] | None, int, bool, int]:
    start_port = valid_proxy_port(start_port)
    last_port = min(start_port + MAX_PORT_ATTEMPTS - 1, 65535)
    selected: list[socket.socket] | None = None
    bound_port = 0

    for port in range(start_port, last_port + 1):
        if selected is None:
            try:
                listeners, bound = listen_dual_loopback(port)
                selected, bound_port = listeners, bound
                continue
            except OSError:
                pass
        else:
            try:
                probe = _bind_listener(socket.AF_INET, ("127.0.0.1", port))
            except OSError:
                pass
            else:
                probe.close()
                continue

        existing, control_port = is_existing_proxy(
            port, start_port, selected is None
        )
        if existing:
            close_sockets(selected or [])
            return None, port, True, control_port

    if not selected:
        raise NoAvailablePortError(
            f"no available proxy port in range {start_port}–{last_port}"
        )
    return selected, bound_port, False, 0


def listen_control_with_fallback(proxy_port: int) -> tuple[list[socket.socket], int]:
    preferred = proxy_port + CONTROL_PORT_OFFSET
    if preferred <= 65535:
        last_port = min(preferred + MAX_CONTROL_PORT_ATTEMPTS - 1, 65535)
        for port in range(preferred, last_port + 1):
            try:
                return listen_dual_loopback(port)
            except OSError:
                continue
    try:
        return listen_dual_loopback(0)
    except OSError as error:
        raise NoAvailablePortError(f"no available control port: {error}") from error
