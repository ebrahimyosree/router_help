"""Lenient raw HTTP response parser and size-limit tests."""

from __future__ import annotations

import io
import zlib

import pytest

from transport import http_wire
from transport.http_wire import (
    MAX_RESPONSE_BODY_BYTES,
    ResponseTooLargeError,
    parse_raw_http_response,
)


def parse(raw: bytes, method: str = "GET"):
    return parse_raw_http_response(io.BytesIO(raw), method)


def test_max_body_is_64mb():
    assert MAX_RESPONSE_BODY_BYTES == 64 * 1024 * 1024


def test_http10_without_status_text_or_content_length():
    raw = b"HTTP/1.0 200\r\nSet-Cookie: A=1\r\nSet-Cookie: B=2\r\n\r\n<html>ok</html>"
    response = parse(raw)
    assert response.status_code == 200
    assert response.headers.get_all("Set-Cookie") == ["A=1", "B=2"]
    assert response.body == b"<html>ok</html>"


def test_chunked_transfer_encoding_with_extensions():
    raw = (
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
        b"5;ext=1\r\nhello\r\n6\r\n world\r\n0\r\n\r\n"
    )
    response = parse(raw)
    assert response.body == b"hello world"


def test_gzip_encoded_response_body():
    payload = b"compressed-router-html"
    compressor = zlib.compressobj(wbits=16 + zlib.MAX_WBITS)
    compressed = compressor.compress(payload) + compressor.flush()
    raw = (
        f"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: {len(compressed)}\r\n\r\n".encode()
        + compressed
    )
    response = parse(raw)
    assert response.body == payload


def test_deflate_encoded_response_body():
    payload = b"deflated-router-html"
    compressed = zlib.compress(payload)
    raw = (
        f"HTTP/1.1 200 OK\r\nContent-Encoding: deflate\r\nContent-Length: {len(compressed)}\r\n\r\n".encode()
        + compressed
    )
    assert parse(raw).body == payload


def test_huge_content_length_short_body_is_lenient():
    raw = b"HTTP/1.1 200 OK\r\nContent-Length: 500000000\r\n\r\nok"
    response = parse(raw)
    assert response.body == b"ok"


class RepeatByteReader:
    def __init__(self, remaining: int):
        self.remaining = remaining

    def read(self, n: int = -1) -> bytes:
        if self.remaining <= 0:
            return b""
        if n is None or n < 0 or n > self.remaining:
            n = self.remaining
        self.remaining -= n
        return b"a" * n


class ConcatReader:
    def __init__(self, *parts):
        self.parts = list(parts)

    def read(self, n: int = -1) -> bytes:
        while self.parts:
            part = self.parts[0]
            data = part.read(n)
            if data:
                return data
            self.parts.pop(0)
        return b""


@pytest.fixture
def small_limit(monkeypatch):
    monkeypatch.setattr(http_wire, "MAX_RESPONSE_BODY_BYTES", 1024 * 1024)
    return 1024 * 1024


def test_content_length_stream_exceeding_limit(small_limit):
    header = f"HTTP/1.1 200 OK\r\nContent-Length: {small_limit + 10}\r\n\r\n".encode()
    stream = ConcatReader(io.BytesIO(header), RepeatByteReader(small_limit + 10))
    with pytest.raises(ResponseTooLargeError):
        parse_raw_http_response(stream, "GET")


def test_eof_stream_exceeding_limit(small_limit):
    stream = ConcatReader(
        io.BytesIO(b"HTTP/1.0 200 OK\r\n\r\n"), RepeatByteReader(small_limit + 10)
    )
    with pytest.raises(ResponseTooLargeError):
        parse_raw_http_response(stream, "GET")


def test_chunked_stream_exceeding_limit(small_limit):
    header = (
        f"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n{small_limit + 10:x}\r\n"
    ).encode()
    stream = ConcatReader(
        io.BytesIO(header),
        RepeatByteReader(small_limit + 10),
        io.BytesIO(b"\r\n0\r\n\r\n"),
    )
    with pytest.raises(ResponseTooLargeError):
        parse_raw_http_response(stream, "GET")


def test_gzip_bomb_exceeding_limit(small_limit):
    compressor = zlib.compressobj(wbits=16 + zlib.MAX_WBITS)
    bomb = bytearray()
    zeros = b"\x00" * (256 * 1024)
    written = 0
    while written <= small_limit:
        bomb += compressor.compress(zeros)
        written += len(zeros)
    bomb += compressor.flush()

    header = (
        f"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: {len(bomb)}\r\n\r\n"
    ).encode()
    stream = ConcatReader(io.BytesIO(header), io.BytesIO(bytes(bomb)))
    with pytest.raises(ResponseTooLargeError):
        parse_raw_http_response(stream, "GET")
