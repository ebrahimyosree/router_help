"""MIME resolution and body/redirect rewriting.
"""

from __future__ import annotations

import posixpath
import re

from devices.models import parse_endpoint
from transport.headers import Headers

STATIC_ASSET_EXTENSIONS = frozenset(
    {".gif", ".png", ".jpg", ".jpeg", ".ico", ".svg", ".css", ".js", ".res"}
)

EXTENSION_MIME_TYPES: dict[str, str] = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".res": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".asp": "text/html; charset=utf-8",
    ".cgi": "text/html; charset=utf-8",
    ".png": "image/png",
    ".gif": "image/gif",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".xml": "text/xml; charset=utf-8",
    ".jar": "application/java-archive",
    ".class": "application/java-vm",
    ".cab": "application/vnd.ms-cab-compressed",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".eot": "application/vnd.ms-fontobject",
    ".bin": "application/octet-stream",
    ".rom": "application/octet-stream",
}

TRANSFORMABLE_EXTENSIONS = frozenset(
    {".html", ".htm", ".asp", ".cgi", ".js", ".res", ".css", ".json", ".xml", ".txt"}
)

_SINGLE_LABEL_REDIRECT_RE = re.compile(
    r"(?i)^https?://([a-z0-9-]+)(:\d+)?(/.*)?$"
)

_AUTHORITY_BOUNDARY = r"($|[^A-Za-z0-9._:@-])"


def is_static_asset(request_path: str) -> bool:
    return _clean_path_ext(request_path) in STATIC_ASSET_EXTENSIONS


def _clean_path_ext(raw_path: str) -> str:
    path = raw_path
    cut = len(path)
    for marker in "?#":
        idx = path.find(marker)
        if idx >= 0:
            cut = min(cut, idx)
    path = path[:cut]
    return posixpath.splitext(path)[1].lower()


def get_accurate_mime_type(request_path: str, headers: Headers, body: bytes) -> str:
    ext = _clean_path_ext(request_path)
    if ext in EXTENSION_MIME_TYPES:
        mime = EXTENSION_MIME_TYPES[ext]
        if mime.startswith("text/") or mime.startswith("application/javascript"):
            upstream = (headers.get("Content-Type") or "").strip()
            if upstream and "charset=" in upstream.lower():
                return upstream
        return mime

    upstream = (headers.get("Content-Type") or "").strip()
    if upstream:
        return upstream

    if body:
        sniffed = _detect_content_type(body)
        if sniffed != "application/octet-stream":
            return sniffed

    return "text/html; charset=utf-8"


def _detect_content_type(body: bytes) -> str:
    """Detects common device content types from the payload prefix."""
    sample = body[:512]
    if sample.startswith(b"GIF87a") or sample.startswith(b"GIF89a"):
        return "image/gif"
    if sample.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if sample.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if sample.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    lower = sample.lstrip().lower()
    if (
        lower.startswith(b"<!doctype html")
        or lower.startswith(b"<html")
        or lower.startswith(b"<head")
    ):
        return "text/html; charset=utf-8"
    if lower.startswith(b"<?xml"):
        return "text/xml; charset=utf-8"
    if sample.startswith(b"%PDF-"):
        return "application/pdf"
    if sample.startswith(b"PK\x03\x04"):
        return "application/zip"
    if sample.startswith(b"\x1f\x8b"):
        return "application/x-gzip"
    textish = True
    for byte in sample:
        if byte <= 0x08 or byte == 0x0B or (0x0E <= byte <= 0x1A) or (0x1C <= byte <= 0x1F):
            textish = False
            break
    if textish and sample:
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def _contains_null_bytes(body: bytes) -> bool:
    return b"\x00" in body[:1024]


def is_transformable_text(request_path: str, computed_mime_type: str, body: bytes) -> bool:
    if _clean_path_ext(request_path) in TRANSFORMABLE_EXTENSIONS:
        return True

    lower = computed_mime_type.lower()
    if (
        "image/" in lower
        or "font/" in lower
        or "octet-stream" in lower
        or "java-archive" in lower
        or "zip" in lower
        or "pdf" in lower
    ):
        return False

    if (
        "html" in lower
        or "javascript" in lower
        or "json" in lower
        or "text" in lower
        or "xml" in lower
    ):
        return not _contains_null_bytes(body)

    return False


def _decode_text(body: bytes) -> tuple[str, str]:
    """Decode as UTF-8 when valid; latin-1 fallback keeps every byte intact."""
    try:
        return body.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return body.decode("latin-1"), "latin-1"


def rewrite_response_body(
    body: str, router_endpoint: str, proxy_port: int, proxy_host: str
) -> str:
    if not body:
        return body
    if not proxy_host:
        proxy_host = "localhost"

    target_host = parse_endpoint(router_endpoint).host
    escaped_host = re.escape(target_host)
    proxy_authority = f"{proxy_host}:{proxy_port}"

    # 1. Standard URLs: http://192.168.1.1:443 or https://192.168.1.1
    url_re = re.compile(
        r"(?i)https?://" + escaped_host + r"(?::\d+)?" + _AUTHORITY_BOUNDARY
    )
    modified = url_re.sub(lambda m: "http://" + proxy_authority + m.group(1), body)

    # 2. JSON / inline JS escaped URLs: https:\/\/192.168.1.1
    escaped_url_re = re.compile(
        r"(?i)https?:\\/\\/" + escaped_host + r"(?::\d+)?" + _AUTHORITY_BOUNDARY
    )
    modified = escaped_url_re.sub(
        lambda m: "http:\\/\\/" + proxy_authority + m.group(1), modified
    )

    # 3. Protocol-relative URLs preceded by quote or parenthesis.
    proto_rel_re = re.compile(
        r"(?i)(['\"(])//" + escaped_host + r"(?::\d+)?" + _AUTHORITY_BOUNDARY
    )
    modified = proto_rel_re.sub(
        lambda m: m.group(1) + "//" + proxy_authority + m.group(2), modified
    )

    # 4. Bare quoted router IP literals.
    single_quoted_re = re.compile(r"'" + escaped_host + r"(:\d+)?'")
    modified = single_quoted_re.sub(lambda m: "'" + proxy_authority + "'", modified)

    double_quoted_re = re.compile(r'"' + escaped_host + r'(:\d+)?"')
    modified = double_quoted_re.sub(lambda m: '"' + proxy_authority + '"', modified)

    return modified


def rewrite_response_text(
    body: bytes, router_endpoint: str, proxy_port: int, proxy_host: str
) -> bytes:
    """Byte-safe wrapper: only rewrites when the payload round-trips exactly."""
    text, encoding = _decode_text(body)
    rewritten = rewrite_response_body(text, router_endpoint, proxy_port, proxy_host)
    if encoding == "utf-8":
        return rewritten.encode("utf-8")
    return rewritten.encode("latin-1", "replace")


def rewrite_redirect_location(
    location: str,
    router_endpoint: str,
    proxy_port: int,
    proxy_host: str,
    rewrite_single_label_host: bool,
) -> str:
    trimmed = (location or "").strip()
    if not trimmed:
        return trimmed
    if not proxy_host:
        proxy_host = "localhost"

    target_host = parse_endpoint(router_endpoint).host
    escaped_host = re.escape(target_host)
    proxy_base = f"http://{proxy_host}:{proxy_port}"

    url_re = re.compile(r"(?i)^https?://" + escaped_host + r"(?::\d+)?" + _AUTHORITY_BOUNDARY)
    if url_re.match(trimmed):
        return url_re.sub(lambda m: proxy_base + m.group(1), trimmed)

    proto_rel_re = re.compile(r"(?i)^//" + escaped_host + r"(?::\d+)?" + _AUTHORITY_BOUNDARY)
    if proto_rel_re.match(trimmed):
        return proto_rel_re.sub(lambda m: proxy_base + m.group(1), trimmed)

    # Dell iDRAC / HPE iLO redirects to internal non-FQDN hostnames.
    if rewrite_single_label_host:
        match = _SINGLE_LABEL_REDIRECT_RE.match(trimmed)
        if match and match.group(1).lower() != "localhost":
            rest = match.group(3) or ""
            return proxy_base + rest

    return trimmed


