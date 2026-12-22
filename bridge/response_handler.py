"""Response composition for the device plane.

Covers the error page and JSON helpers used by both planes; header filtering
and caching rules live with the forwarding pipeline in ``request_handler.py``.
"""

from __future__ import annotations

import json

from app.translations import select_language
from bridge import pages
from bridge.http_support import Request, ResponseWriter
from bridge.security import opener_url


def write_json(writer: ResponseWriter, status: int, payload) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    writer.set_header("Content-Type", "application/json; charset=utf-8")
    writer.set_header("Content-Length", str(len(data)))
    writer.write_header(status)
    writer.write(data)


def write_proxy_error(
    request: Request,
    writer: ResponseWriter,
    target: str,
    error_message: str,
    proxy_port: int,
    control_port: int,
    proxy_host: str,
) -> None:
    writer.set_header("Content-Type", "text/html; charset=utf-8")
    writer.set_header("Cache-Control", "no-store")
    writer.set_header("X-Content-Type-Options", "nosniff")
    writer.set_header("X-Legacy-Router-Proxy", "1")

    opener_port = control_port if control_port > 0 else proxy_port
    opener = opener_url(proxy_host, opener_port, "")
    language = select_language("", request.headers.get("Accept-Language"))
    body = pages.render_error(language, target, error_message, opener).encode("utf-8")
    writer.set_header("Content-Length", str(len(body)))
    writer.write_header(502)
    if request.method.upper() != "HEAD":
        writer.write(body)
