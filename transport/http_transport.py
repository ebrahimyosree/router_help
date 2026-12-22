"""Raw HTTP exchange over an established socket.
"""

from __future__ import annotations

from devices.models import Endpoint
from transport.http_wire import (
    UpstreamRequest,
    UpstreamResponse,
    build_raw_http_request,
    parse_raw_http_response,
)


def exchange(
    sock,
    endpoint: Endpoint,
    req: UpstreamRequest,
    cookie_header: str,
    timeout: float,
) -> UpstreamResponse:
    sock.settimeout(timeout)
    wire_request = build_raw_http_request(endpoint, req, cookie_header)
    sock.sendall(wire_request)
    reader = sock.makefile("rb", buffering=16 * 1024)
    try:
        return parse_raw_http_response(reader, req.method)
    finally:
        try:
            reader.close()
        except OSError:
            pass
