"""HTTP/1.1 request/response adapter used by both local planes.

Provides keep-alive, chunked request decoding, duplicate-header
preservation and streaming responses for both local planes.
"""

from __future__ import annotations

import http.server
import socket
import urllib.parse
from dataclasses import dataclass

from transport.headers import Headers

MAX_BODY_BYTES = 64 * 1024 * 1024
READ_HEADER_TIMEOUT = 30.0


@dataclass
class Request:
    method: str
    path: str
    raw_path: str
    query: dict[str, list[str]]
    headers: Headers
    host: str
    body: bytes = b""
    http_version: str = "HTTP/1.1"
    client_address: tuple = ("", 0)

    def query_first(self, name: str) -> str:
        values = self.query.get(name) or []
        return values[0] if values else ""


class ResponseWriter:
    """Thin wrapper around BaseHTTPRequestHandler with explicit header order."""

    def __init__(self, handler: http.server.BaseHTTPRequestHandler) -> None:
        self._handler = handler
        self._headers = Headers()
        self._status: int | None = None
        self.streaming = False

    @property
    def headers(self) -> Headers:
        return self._headers

    @property
    def started(self) -> bool:
        return self._status is not None

    @property
    def status(self) -> int | None:
        return self._status

    def set_header(self, name: str, value: str) -> None:
        self._headers.set(name, value)

    def add_header(self, name: str, value: str) -> None:
        self._headers.add(name, value)

    def write_header(self, status: int) -> None:
        if self._status is not None:
            return
        self._status = status
        self._handler.send_response(status)
        has_length = False
        for name, value in self._headers.raw_items():
            if name.lower() == "content-length":
                has_length = True
            self._handler.send_header(name, value)
        if not has_length and status not in (204, 304) and not self.streaming:
            # HTTP/1.1 requires a length for keep-alive correctness; callers
            # normally set one explicitly, this is only a safety net.
            self._handler.send_header("Content-Length", "0")
        self._handler.end_headers()

    def write(self, data: bytes) -> None:
        if not data:
            return
        if self._status is None:
            self.write_header(200)
        self._handler.wfile.write(data)

    def flush(self) -> None:
        try:
            self._handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def respond(self, status: int, body: bytes = b"", content_type: str | None = None) -> None:
        if content_type:
            self.set_header("Content-Type", content_type)
        self.set_header("Content-Length", str(len(body)))
        self.write_header(status)
        if body:
            self.write(body)

    def client_gone(self) -> bool:
        """Best-effort detection of a closed peer while streaming."""
        import select

        socket_ = self._handler.connection
        try:
            readable, _, _ = select.select([socket_], [], [], 0)
            if not readable:
                return False
            return socket_.recv(1, socket.MSG_PEEK) == b""
        except OSError:
            return True


def write_http_error(writer: ResponseWriter, message: str, status: int) -> None:
    """Writes a plain-text HTTP error response."""
    body = (message + "\n").encode("utf-8")
    writer.set_header("Content-Type", "text/plain; charset=utf-8")
    writer.set_header("X-Content-Type-Options", "nosniff")
    writer.set_header("Content-Length", str(len(body)))
    writer.write_header(status)
    writer.write(body)


def write_not_found(writer: ResponseWriter) -> None:
    write_http_error(writer, "404 page not found", 404)


def group_headers(headers: Headers) -> list[tuple[str, list[str]]]:
    """Group values by case-insensitive key, keeping first-seen order."""
    grouped: list[tuple[str, list[str]]] = []
    index: dict[str, int] = {}
    for key, value in headers.raw_items():
        lower = key.lower()
        if lower in index:
            grouped[index[lower]][1].append(value)
        else:
            index[lower] = len(grouped)
            grouped.append((key, [value]))
    return grouped


def build_request(handler: http.server.BaseHTTPRequestHandler) -> Request:
    parsed = urllib.parse.urlsplit(handler.path)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    headers = Headers(handler.headers.raw_items())
    host = headers.get("Host") or ""
    body = _read_body(handler, headers)
    return Request(
        method=handler.command or "GET",
        path=parsed.path or "/",
        raw_path=handler.path or "/",
        query=query,
        headers=headers,
        host=host,
        body=body,
        http_version=handler.request_version or "HTTP/1.1",
        client_address=handler.client_address or ("", 0),
    )


def _read_body(handler: http.server.BaseHTTPRequestHandler, headers: Headers) -> bytes:
    transfer_encoding = (headers.get("Transfer-Encoding") or "").lower()
    if "chunked" in transfer_encoding:
        return _read_chunked(handler.rfile, MAX_BODY_BYTES)
    content_length = headers.get("Content-Length")
    if content_length is None:
        return b""
    try:
        length = int(content_length.strip())
    except (ValueError, AttributeError):
        return b""
    if length <= 0:
        return b""
    to_read = min(length, MAX_BODY_BYTES)
    data = _read_exactly(handler.rfile, to_read)
    if length > MAX_BODY_BYTES:
        # The body is capped at 64 MB; leftover bytes would desynchronize
        # keep-alive, so this connection is closed.
        handler.close_connection = True
    return data


def _read_exactly(reader, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        chunk = reader.read(count - len(chunks))
        if not chunk:
            break
        chunks += chunk
    return bytes(chunks)


def _read_line(reader, limit: int) -> bytes:
    line = reader.readline(limit + 1)
    if len(line) > limit:
        raise ValueError("line too long")
    return line


def _read_chunked(reader, max_bytes: int) -> bytes:
    body = bytearray()
    while True:
        line = _read_line(reader, 64 * 1024)
        if not line:
            break
        size_text = line.split(b";", 1)[0].strip()
        try:
            size = int(size_text, 16)
        except ValueError:
            break
        if size == 0:
            # trailers
            while True:
                trailer = _read_line(reader, 64 * 1024)
                if trailer in (b"\r\n", b"\n", b""):
                    break
            break
        remaining = max_bytes - len(body)
        if remaining <= 0:
            break
        chunk = _read_exactly(reader, min(size, remaining))
        body += chunk
        _read_line(reader, 64 * 1024)  # trailing CRLF
    return bytes(body)


class BridgeRequestHandler(http.server.BaseHTTPRequestHandler):
    """Dispatches every method to the plane bound to the server instance."""

    protocol_version = "HTTP/1.1"
    server_version = "legacy-router-opener"
    sys_version = ""

    def setup(self) -> None:
        super().setup()
        try:
            self.connection.settimeout(READ_HEADER_TIMEOUT)
        except OSError:
            pass

    def _dispatch(self) -> None:
        try:
            self.connection.settimeout(None)
        except OSError:
            pass
        plane = self.server.plane  # type: ignore[attr-defined]
        writer = ResponseWriter(self)
        try:
            request = build_request(self)
            plane.handle(request, writer)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001 - last-resort guard
            self.close_connection = True
            try:
                plane.report_internal_error(exc)
            except Exception:  # noqa: BLE001
                pass
            if not writer.started:
                try:
                    writer.respond(
                        500,
                        b"Internal bridge error",
                        "text/plain; charset=utf-8",
                    )
                except OSError:
                    pass
        finally:
            if writer.streaming:
                self.close_connection = True

    do_GET = _dispatch
    do_POST = _dispatch
    do_HEAD = _dispatch
    do_PUT = _dispatch
    do_DELETE = _dispatch
    do_PATCH = _dispatch
    do_OPTIONS = _dispatch
    do_TRACE = _dispatch

    def log_message(self, format: str, *args) -> None:
        # The bridge keeps its own structured activity log.
        pass

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except (TimeoutError, BrokenPipeError, ConnectionResetError):
            self.close_connection = True


class BridgeHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, plane, address_family: int) -> None:
        self.address_family = address_family
        self.plane = plane
        super().__init__(address, BridgeRequestHandler)


def server_from_bound_socket(sock: socket.socket, plane) -> BridgeHTTPServer:
    """Build a ThreadingHTTPServer around an already-bound listening socket."""

    class _BoundSocketServer(BridgeHTTPServer):
        def __init__(self, provided_socket: socket.socket) -> None:
            self._provided_socket = provided_socket
            super().__init__(
                provided_socket.getsockname(), plane, provided_socket.family
            )

        def server_bind(self) -> None:
            self.socket.close()
            self.socket = self._provided_socket
            self.server_address = self.socket.getsockname()
            self.server_name = self.server_address[0]
            self.server_port = self.server_address[1]

        def server_activate(self) -> None:
            # The provided socket is already listening.
            pass

    return _BoundSocketServer(sock)
