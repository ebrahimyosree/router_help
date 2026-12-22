"""Protected Quit page and confirmation stream.
"""

from __future__ import annotations

import hmac
import secrets
import time
import urllib.parse

from app.translations import select_language, text
from bridge import pages
from bridge.http_support import (
    Request,
    ResponseWriter,
    write_http_error,
    write_not_found,
)
from bridge.security import (
    is_allowed_loopback_host,
    is_allowed_loopback_origin,
    opener_url,
)

QUIT_PATH = "/quit"

_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; "
    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; "
    "base-uri 'none'"
)

MAX_QUIT_BODY_BYTES = 1024


class QuitHandler:
    def __init__(self, control_port: int, process) -> None:
        self.control_port = control_port
        self.token = secrets.token_urlsafe(16)
        self.process = process

    def handle(self, request: Request, writer: ResponseWriter) -> None:
        writer.set_header("Cache-Control", "no-store")
        writer.set_header("Content-Security-Policy", _CSP)
        writer.set_header("Referrer-Policy", "same-origin")
        writer.set_header("X-Frame-Options", "DENY")
        writer.set_header("X-Content-Type-Options", "nosniff")

        if not is_allowed_loopback_host(request.host, self.control_port):
            write_not_found(writer)
            return

        if request.path == QUIT_PATH + "/events":
            self._watch_confirmation(request, writer)
            return
        if request.path == QUIT_PATH + "/watch.js":
            if request.method != "GET":
                write_not_found(writer)
                return
            asset = pages.serve_asset("quit-watch.js")
            if asset is None:
                write_not_found(writer)
                return
            content_type, data = asset
            writer.set_header("Content-Type", content_type)
            writer.set_header("X-Content-Type-Options", "nosniff")
            writer.set_header("Content-Length", str(len(data)))
            writer.write_header(200)
            writer.write(data)
            return
        if request.path != QUIT_PATH:
            write_not_found(writer)
            return

        language = select_language(
            request.query_first("lang"), request.headers.get("Accept-Language")
        )
        opener = opener_url(request.host, self.control_port, "lang=" + language)

        if request.method == "GET":
            body = pages.render_quit(language, opener, self.token).encode("utf-8")
            writer.set_header("Content-Type", "text/html; charset=utf-8")
            writer.set_header("Content-Length", str(len(body)))
            writer.write_header(200)
            writer.write(body)
            return

        if request.method == "POST":
            sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip()
            if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
                write_http_error(
                    writer, text(language, "quit_wrong_origin"), 403
                )
                return
            origin = (request.headers.get("Origin") or "").strip()
            if not is_allowed_loopback_origin(
                origin, self.control_port
            ) or origin.lower() != ("http://" + request.host).lower():
                write_http_error(
                    writer, text(language, "quit_wrong_origin"), 403
                )
                return
            form = {}
            if len(request.body) <= MAX_QUIT_BODY_BYTES:
                parsed = urllib.parse.parse_qs(
                    request.body.decode("latin-1", "replace"),
                    keep_blank_values=True,
                )
                form = {key: values[0] for key, values in parsed.items() if values}
            submitted = form.get("token", "")
            if not hmac.compare_digest(submitted, self.token):
                write_http_error(
                    writer, text(language, "quit_invalid_token"), 403
                )
                return
            body = pages.render_quit(language, opener, "").encode("utf-8")
            writer.set_header("Content-Type", "text/html; charset=utf-8")
            writer.set_header("Content-Length", str(len(body)))
            writer.write_header(200)
            writer.write(body)
            writer.flush()
            if self.process is not None:
                self.process.stop(None)
            return

        writer.set_header("Allow", "GET, POST")
        write_http_error(writer, text(language, "quit_wrong_method"), 405)

    def _watch_confirmation(self, request: Request, writer: ResponseWriter) -> None:
        if (
            self.process is None
            or request.method != "GET"
            or request.headers.get("Sec-Fetch-Site") != "same-origin"
        ):
            write_not_found(writer)
            return

        end_tab = self.process.register_opener()
        try:
            writer.streaming = True
            writer.set_header("Content-Type", "text/event-stream")
            writer.set_header("Cache-Control", "no-cache")
            writer.set_header("Connection", "keep-alive")
            writer.write_header(200)
            writer.write(b": connected\n\n")
            writer.flush()
            stopping = self.process.stream_stop()
            while not stopping.is_set():
                if writer.client_gone():
                    break
                time.sleep(0.2)
        finally:
            end_tab()
