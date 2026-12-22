"""Device-plane HTTP handler.
"""

from __future__ import annotations

from bridge.http_support import Request, ResponseWriter, write_not_found
from bridge.request_handler import handle_proxy
from bridge.security import is_allowed_loopback_host, opener_url


class DevicePlane:
    def __init__(self, server) -> None:
        self.server = server

    def handle(self, request: Request, writer: ResponseWriter) -> None:
        if not is_allowed_loopback_host(request.host, self.server.proxy_port()):
            write_not_found(writer)
            return

        path = request.path
        if path == "/_bridge/api/ping":
            if request.method != "GET":
                write_not_found(writer)
                return
            self._write_ping(writer)
            return
        if path in ("/_bridge", "/_bridge/"):
            if request.method in ("GET", "HEAD") and self.server.control_port() > 0:
                writer.set_header("Cache-Control", "no-store")
                raw_query = request.raw_path.partition("?")[2]
                location = opener_url(
                    request.host, self.server.control_port(), raw_query
                )
                writer.set_header("Location", location)
                writer.set_header("Content-Length", "0")
                writer.write_header(302)
                return
            write_not_found(writer)
            return
        if path.startswith("/_bridge/"):
            write_not_found(writer)
            return

        handle_proxy(self.server, request, writer)

    def _write_ping(self, writer: ResponseWriter) -> None:
        import json

        writer.set_header("X-Legacy-Router-Proxy", "1")
        writer.set_header("Cache-Control", "no-store")
        requested = self.server.requested_port()
        if requested > 0:
            writer.set_header("X-Legacy-Router-Requested-Port", str(requested))
        control = self.server.control_port()
        if control > 0:
            writer.set_header("X-Legacy-Router-Control-Port", str(control))
        body = json.dumps({"ok": True, "proxy": "legacy-router-opener"}).encode(
            "utf-8"
        )
        writer.set_header("Content-Type", "application/json; charset=utf-8")
        writer.set_header("Content-Length", str(len(body)))
        writer.write_header(200)
        writer.write(body)

    def report_internal_error(self, error: BaseException) -> None:
        self.server.append_log(f"[ERR] Device handler failure: {error}")
