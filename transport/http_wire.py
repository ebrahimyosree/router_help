"""Raw HTTP/1.x wire protocol for legacy devices.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field

from devices.models import Endpoint, redact_query  # noqa: F401  (re-exported convenience)
from transport.headers import Headers

MAX_RESPONSE_BODY_BYTES = 64 * 1024 * 1024


class ResponseTooLargeError(Exception):
    def __init__(self) -> None:
        super().__init__("upstream response body exceeded 64MB limit")


@dataclass
class UpstreamRequest:
    method: str
    path: str
    headers: Headers = field(default_factory=Headers)
    body: bytes = b""


@dataclass
class UpstreamResponse:
    status_code: int
    status_text: str
    headers: Headers
    body: bytes


_PROXY_AUTHORITY_RE = re.compile(
    r"(?i)https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?"
)

_STRIPPED_OUTGOING_HEADERS = frozenset(
    {
        "host",
        "referer",
        "origin",
        "accept",
        "accept-encoding",
        "connection",
        "keep-alive",
        "proxy-connection",
        "cookie",
        "content-length",
        "content-type",
        "if-modified-since",
        "if-none-match",
        "upgrade-insecure-requests",
    }
)


def build_raw_http_request(
    endpoint: Endpoint, req: UpstreamRequest, cookie_header: str
) -> bytes:
    out = bytearray()
    req_path = req.path or "/"
    if not req_path.startswith("/"):
        req_path = "/" + req_path

    scheme_authority = endpoint.url
    incoming_referer = req.headers.get("Referer") or ""
    outgoing_referer = scheme_authority + "/"
    if incoming_referer.strip():
        outgoing_referer = _PROXY_AUTHORITY_RE.sub(
            scheme_authority, incoming_referer
        )

    out += req.method.encode("latin-1", "replace") + b" "
    out += req_path.encode("latin-1", "replace") + b" HTTP/1.1\r\n"
    out += b"Host: " + endpoint.authority.encode("latin-1", "replace") + b"\r\n"
    out += b"Referer: " + outgoing_referer.encode("latin-1", "replace") + b"\r\n"
    out += b"Origin: " + scheme_authority.encode("latin-1", "replace") + b"\r\n"
    out += (
        b"Accept: text/html,application/xhtml+xml,application/xml;q=0.9,"
        b"*/*;q=0.8\r\n"
    )
    out += b"Accept-Encoding: identity\r\n"
    out += b"Connection: close\r\n"

    for key, values in _group_headers(req.headers):
        if key.lower() in _STRIPPED_OUTGOING_HEADERS:
            continue
        for value in values:
            out += f"{key}: {value}\r\n".encode("latin-1", "replace")

    if cookie_header:
        out += b"Cookie: " + cookie_header.encode("latin-1", "replace") + b"\r\n"

    if req.body:
        content_type = req.headers.get("Content-Type") or (
            "application/x-www-form-urlencoded"
        )
        out += b"Content-Type: " + content_type.encode("latin-1", "replace") + b"\r\n"
        out += f"Content-Length: {len(req.body)}\r\n".encode("latin-1")
    elif req.method.upper() in ("POST", "PUT"):
        out += b"Content-Length: 0\r\n"

    out += b"\r\n"
    if req.body:
        out += req.body
    return bytes(out)


def _group_headers(headers: Headers) -> list[tuple[str, list[str]]]:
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


def _is_eof_error(exc: BaseException) -> bool:
    return isinstance(
        exc,
        (
            EOFError,
            ConnectionResetError,
            BrokenPipeError,
            zlib.error,
        ),
    ) or "unexpected eof" in str(exc).lower()


def is_clean_or_abrupt_eof(exc: BaseException) -> bool:
    """Legacy servers often close TCP after the body without TLS close_notify."""
    if exc is None:
        return False
    if isinstance(exc, (EOFError, ConnectionResetError)):
        return True
    msg = str(exc).lower()
    return (
        "unexpected eof" in msg
        or "use of closed network connection" in msg
        or "connection reset" in msg
    )


def read_header_line_lenient(reader) -> str:
    line = bytearray()
    while True:
        try:
            byte = reader.read(1)
        except OSError as exc:
            if line and is_clean_or_abrupt_eof(exc):
                return bytes(line).rstrip(b"\r").decode("latin-1", "replace")
            raise
        if not byte:
            if line:
                return bytes(line).rstrip(b"\r").decode("latin-1", "replace")
            raise EOFError("unexpected EOF while reading header line")
        if byte == b"\n":
            return bytes(line).rstrip(b"\r").decode("latin-1", "replace")
        line += byte
        if len(line) > 64 * 1024:
            raise ValueError("upstream HTTP header line exceeded 64KB")


def parse_status_line_lenient(line: str) -> tuple[int, str]:
    parts = line.strip().split(" ", 2)
    if len(parts) < 2:
        return 200, "OK"
    try:
        code = int(parts[1].strip())
    except ValueError:
        return 200, "OK"
    if code < 100 or code > 599:
        return 200, "OK"
    text = "OK"
    if len(parts) > 2 and parts[2].strip():
        text = parts[2].strip()
    return code, text


def _read_bounded_stream(reader, max_bytes: int, chunk_size: int = 8192) -> bytes:
    if chunk_size <= 0:
        chunk_size = 8192
    out = bytearray()
    while True:
        try:
            chunk = reader.read(chunk_size)
        except OSError as exc:
            if is_clean_or_abrupt_eof(exc):
                return bytes(out)
            raise
        except EOFError:
            return bytes(out)
        if not chunk:
            return bytes(out)
        if len(out) + len(chunk) > max_bytes:
            raise ResponseTooLargeError()
        out += chunk


def _read_exact_lenient(reader, count: int) -> bytes:
    if count <= 0:
        return b""
    limit = min(count, MAX_RESPONSE_BODY_BYTES + 1)

    class _Limited:
        def __init__(self, inner, remaining: int) -> None:
            self._inner = inner
            self._remaining = remaining

        def read(self, n: int = -1) -> bytes:
            if self._remaining <= 0:
                return b""
            if n is None or n < 0 or n > self._remaining:
                n = self._remaining
            data = self._inner.read(n)
            self._remaining -= len(data)
            return data

    return _read_bounded_stream(
        _Limited(reader, limit),
        MAX_RESPONSE_BODY_BYTES,
        min(limit, 32 * 1024) or 1,
    )


def _read_until_eof_lenient(reader) -> bytes:
    return _read_bounded_stream(reader, MAX_RESPONSE_BODY_BYTES, 8192)


def _read_chunked_body_lenient(reader) -> bytes:
    out = bytearray()
    while True:
        try:
            size_line = read_header_line_lenient(reader)
        except (EOFError, OSError) as exc:
            if is_clean_or_abrupt_eof(exc):
                return bytes(out)
            raise
        size_line = size_line.strip()
        if not size_line:
            continue
        hex_part = size_line.split(";", 1)[0].strip()
        try:
            chunk_size = int(hex_part, 16)
        except ValueError:
            return bytes(out)
        if chunk_size < 0:
            return bytes(out)
        if chunk_size == 0:
            while True:
                try:
                    trailer = read_header_line_lenient(reader)
                except (EOFError, OSError):
                    break
                if not trailer:
                    break
            return bytes(out)

        remaining = MAX_RESPONSE_BODY_BYTES - len(out)
        chunk = _read_exact_lenient(reader, min(chunk_size, remaining + 1))
        if len(out) + len(chunk) > MAX_RESPONSE_BODY_BYTES:
            raise ResponseTooLargeError()
        out += chunk
        # Trailing CRLF after the chunk data.
        try:
            read_header_line_lenient(reader)
        except (EOFError, OSError):
            pass


def _decompress_bounded(data: bytes, wbits: int) -> bytes | None:
    try:
        decompressor = zlib.decompressobj(wbits)
        out = bytearray()
        pending = data
        while pending:
            chunk = decompressor.decompress(pending, 64 * 1024)
            pending = decompressor.unconsumed_tail
            if len(out) + len(chunk) > MAX_RESPONSE_BODY_BYTES:
                raise ResponseTooLargeError()
            out += chunk
            if decompressor.eof:
                break
        tail = decompressor.flush()
        if len(out) + len(tail) > MAX_RESPONSE_BODY_BYTES:
            raise ResponseTooLargeError()
        out += tail
        return bytes(out)
    except ResponseTooLargeError:
        raise
    except zlib.error:
        return None


def decompress_if_needed(body: bytes, encoding: str) -> bytes:
    if not body or not encoding:
        return body
    encoding = encoding.lower()
    if "gzip" in encoding:
        result = _decompress_bounded(body, 16 + zlib.MAX_WBITS)
        return body if result is None else result
    if "deflate" in encoding:
        result = _decompress_bounded(body, zlib.MAX_WBITS)
        if result is not None:
            return result
        result = _decompress_bounded(body, -zlib.MAX_WBITS)
        if result is not None:
            return result
        return body
    return body


def parse_raw_http_response(reader, request_method: str) -> UpstreamResponse:
    header_lines: list[str] = []
    while True:
        try:
            line = read_header_line_lenient(reader)
        except (EOFError, OSError) as exc:
            # EOF right after headers without the final blank line: treat the
            # header block as complete when at least one line was read.
            if header_lines and is_clean_or_abrupt_eof(exc):
                break
            raise
        if line == "":
            if not header_lines:
                continue
            break
        header_lines.append(line)

    if not header_lines:
        raise EOFError("empty upstream response")

    status_code, status_text = parse_status_line_lenient(header_lines[0])
    headers = Headers()
    for line in header_lines[1:]:
        colon = line.find(":")
        if colon <= 0:
            continue
        key = line[:colon].strip()
        value = line[colon + 1 :].strip()
        if key:
            headers.add(key, value)

    no_body = (
        100 <= status_code <= 199
        or status_code == 204
        or status_code == 304
        or request_method.upper() == "HEAD"
    )

    raw_body = b""
    if not no_body:
        transfer_encoding = (headers.get("Transfer-Encoding") or "").lower()
        content_length = (headers.get("Content-Length") or "").strip()
        if "chunked" in transfer_encoding:
            raw_body = _read_chunked_body_lenient(reader)
        elif content_length:
            try:
                length = int(content_length)
            except ValueError:
                raw_body = _read_until_eof_lenient(reader)
            else:
                if length <= 0:
                    raw_body = b""
                else:
                    raw_body = _read_exact_lenient(reader, length)
        else:
            raw_body = _read_until_eof_lenient(reader)

    body = decompress_if_needed(
        raw_body, (headers.get("Content-Encoding") or "").strip().lower()
    )
    return UpstreamResponse(
        status_code=status_code,
        status_text=status_text,
        headers=headers,
        body=body,
    )
