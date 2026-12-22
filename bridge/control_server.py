"""Control-plane HTTP handler.
"""

from __future__ import annotations

import json
import queue
import time

from bridge import pages
from bridge.http_support import (
    Request,
    ResponseWriter,
    write_http_error,
    write_not_found,
)
from bridge.response_handler import write_json
from bridge.security import (
    is_allowed_loopback_host,
    is_allowed_loopback_origin,
)
from devices.models import TargetValidationError
from transport.client import SelfTargetBlockedError

MAX_CONFIG_BODY_BYTES = 64 * 1024
SSE_PING_SECONDS = 15.0


def classify_target_error(error: BaseException) -> str:
    if isinstance(error, SelfTargetBlockedError):
        return "address_self_blocked"
    message = str(error)
    if "empty" in message:
        return "address_required"
    if "whitespace" in message:
        return "address_spaces"
    return "address_invalid"


class ControlPlane:
    def __init__(
        self,
        server,
        quit_handler,
        register_opener=None,
    ) -> None:
        self.server = server
        self.quit_handler = quit_handler
        self._register_opener = register_opener or (lambda: (lambda: None))

    # ------------------------------------------------------------------ entry
    def handle(self, request: Request, writer: ResponseWriter) -> None:
        if not is_allowed_loopback_host(request.host, self.server.control_port()):
            write_not_found(writer)
            return

        if self._is_opener_stream(request):
            end_tab = self._register_opener()
            try:
                self._handle_sse(request, writer)
            finally:
                end_tab()
            return

        if request.path == self.server.quit_url() or request.path.startswith(
            self.server.quit_url() + "/"
        ):
            self.quit_handler.handle(request, writer)
            return

        self._handle_control(request, writer)

    def _is_opener_stream(self, request: Request) -> bool:
        return (
            request.path == "/_bridge/events"
            and request.method == "GET"
            and request.query_first("opener") == "1"
            and request.headers.get("Sec-Fetch-Site") == "same-origin"
            and is_allowed_loopback_host(request.host, self.server.control_port())
        )

    def report_internal_error(self, error: BaseException) -> None:
        self.server.append_log(f"[ERR] Control handler failure: {error}")

    # ---------------------------------------------------------------- routing
    def _handle_control(self, request: Request, writer: ResponseWriter) -> None:
        writer.set_header("X-Legacy-Router-Proxy", "1")
        writer.set_header("Cache-Control", "no-store")
        writer.set_header("X-Frame-Options", "DENY")
        writer.set_header("Referrer-Policy", "same-origin")
        writer.set_header("X-Content-Type-Options", "nosniff")

        path = request.path
        method = request.method

        if path in ("/_bridge", "/_bridge/") and method == "GET":
            writer.set_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'self'; script-src 'self'; "
                "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; "
                "base-uri 'none'",
            )
            writer.set_header("Content-Type", "text/html; charset=utf-8")
            snapshot = self.server.snapshot()
            from app.translations import select_language

            language = select_language(
                request.query_first("lang"), request.headers.get("Accept-Language")
            )
            body = pages.render_bridge(
                language,
                snapshot.target,
                snapshot.detected_gateway,
                self.server.quit_url(),
                snapshot.to_dict(),
            ).encode("utf-8")
            writer.set_header("Content-Length", str(len(body)))
            writer.write_header(200)
            writer.write(body)
            return

        if path.startswith("/_bridge/assets/") and method in ("GET", "HEAD"):
            asset = pages.serve_asset(path[len("/_bridge/assets/") :])
            if asset is None:
                write_not_found(writer)
                return
            content_type, data = asset
            writer.set_header("Content-Type", content_type)
            writer.set_header("X-Content-Type-Options", "nosniff")
            writer.set_header("Content-Length", str(len(data)))
            writer.write_header(200)
            if method != "HEAD":
                writer.write(data)
            return

        if path == "/_bridge/api/ping" and method == "GET":
            self.write_ping(writer)
            return

        if path == "/_bridge/api/state" and method == "GET":
            if not self._allow_read(request, writer):
                return
            write_json(writer, 200, self.server.snapshot().to_dict())
            return

        if path == "/_bridge/api/config" and method == "POST":
            if not self._require_csrf(request, writer, require_json=True):
                return
            try:
                payload = json.loads(request.body[:MAX_CONFIG_BODY_BYTES] or b"{}")
            except (ValueError, UnicodeDecodeError):
                write_json(
                    writer, 400, {"error": "invalid JSON payload"}
                )
                return
            if not isinstance(payload, dict):
                write_json(writer, 400, {"error": "invalid JSON payload"})
                return
            target = payload.get("target") or ""
            preset = payload.get("preset") or ""
            try:
                self.server.update_target(str(target), str(preset))
            except (TargetValidationError, SelfTargetBlockedError) as exc:
                write_json(
                    writer,
                    400,
                    {"error": str(exc), "errorKey": classify_target_error(exc)},
                )
                return
            write_json(writer, 200, self.server.snapshot().to_dict())
            return

        if path == "/_bridge/api/reset" and method == "POST":
            if not self._require_csrf(request, writer, require_json=False):
                return
            evicted = self.server.profile.reset()
            for key in evicted:
                writer.add_header("Set-Cookie", f"{key}=; Path=/; Max-Age=0")
            writer.set_header("Clear-Site-Data", '"cookies"')
            self.server.append_log(
                "[RESET] Cleared session cookies, browser auth state, and static cache"
            )
            write_json(writer, 200, self.server.snapshot().to_dict())
            return

        if path == "/_bridge/api/detect-gateway" and method == "POST":
            if not self._require_csrf(request, writer, require_json=False):
                return
            from devices.gateway import detect_default_gateway

            gateway = detect_default_gateway()
            self.server.set_detected_gateway(gateway)
            self.server.append_log(
                f"[GATEWAY] Auto-detected LAN gateway: {gateway}"
            )
            write_json(writer, 200, {"gateway": gateway})
            return

        if path == "/_bridge/api/logs/clear" and method == "POST":
            if not self._require_csrf(request, writer, require_json=False):
                return
            self.server.clear_logs()
            write_json(writer, 200, {"ok": True})
            return

        if path == "/_bridge/events" and method == "GET":
            if not self._allow_read(request, writer):
                return
            self._handle_sse(request, writer)
            return

        write_not_found(writer)

    # ------------------------------------------------------------------- ping
    def write_ping(self, writer: ResponseWriter) -> None:
        writer.set_header("X-Legacy-Router-Proxy", "1")
        writer.set_header("Cache-Control", "no-store")
        requested = self.server.requested_port()
        if requested > 0:
            writer.set_header("X-Legacy-Router-Requested-Port", str(requested))
        control = self.server.control_port()
        if control > 0:
            writer.set_header("X-Legacy-Router-Control-Port", str(control))
        body = json.dumps(
            {"ok": True, "proxy": "legacy-router-opener"}
        ).encode("utf-8")
        writer.set_header("Content-Type", "application/json; charset=utf-8")
        writer.set_header("Content-Length", str(len(body)))
        writer.write_header(200)
        writer.write(body)

    # ------------------------------------------------------------------- CSRF
    def _require_csrf(
        self, request: Request, writer: ResponseWriter, require_json: bool
    ) -> bool:
        sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip()
        if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
            write_json(
                writer, 403, {"error": "cross-site request rejected"}
            )
            return False
        origin = (request.headers.get("Origin") or "").strip()
        if not is_allowed_loopback_origin(origin, self.server.control_port()):
            write_json(writer, 403, {"error": "invalid origin"})
            return False
        if require_json:
            content_type = request.headers.get("Content-Type") or ""
            media_type = content_type.split(";", 1)[0].strip().lower()
            if media_type != "application/json":
                write_json(
                    writer,
                    415,
                    {"error": "Content-Type must be application/json"},
                )
                return False
        return True

    def _allow_read(self, request: Request, writer: ResponseWriter) -> bool:
        sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip()
        if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
            write_http_error(writer, "cross-site request rejected", 403)
            return False
        return True

    # -------------------------------------------------------------------- SSE
    def _handle_sse(self, request: Request, writer: ResponseWriter) -> None:
        writer.streaming = True
        writer.set_header("Content-Type", "text/event-stream")
        writer.set_header("Cache-Control", "no-cache")
        writer.set_header("Connection", "keep-alive")
        writer.write_header(200)

        channel = self.server.subscribe_sse()
        try:
            def send() -> bool:
                payload = json.dumps(
                    self.server.snapshot().to_dict(), ensure_ascii=False
                )
                try:
                    writer.write(f"data: {payload}\n\n".encode())
                    writer.flush()
                    return True
                except OSError:
                    return False

            if not send():
                return
            stopping = self.server.stopping_event()
            last_ping = time.monotonic()
            while True:
                if stopping is not None and stopping.is_set():
                    return
                if writer.client_gone():
                    return
                try:
                    channel.get(timeout=0.25)
                    if not send():
                        return
                except queue.Empty:
                    pass
                if time.monotonic() - last_ping >= SSE_PING_SECONDS:
                    try:
                        writer.write(b": ping\n\n")
                        writer.flush()
                    except OSError:
                        return
                    last_ping = time.monotonic()
        finally:
            self.server.unsubscribe_sse(channel)
