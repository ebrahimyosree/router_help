"""Lenient legacy TLS & HTTP upstream client.
"""

from __future__ import annotations

import errno
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from devices.models import (
    Endpoint,
    is_loopback_or_unspecified_host,
    parse_endpoint,
    redact_query,
)
from devices.profiles import HardwarePreset
from transport.certificates import TLSInfo, extract_tls_info, plain_http_info
from transport.http_transport import exchange
from transport.http_wire import UpstreamRequest, UpstreamResponse
from transport.limiter import SlotLimiter
from transport.tls_transport import CONNECT_TIMEOUT, IO_TIMEOUT, dial_tcp, wrap_tls

DEFAULT_MAX_RETRIES = 2
RETRY_DELAY_SECONDS = 0.2
DNS_TIMEOUT_SECONDS = 2.0


class SelfTargetBlockedError(Exception):
    """The target resolves to a loopback/unspecified address on our own port."""


class RecordHeaderError(Exception):
    """The peer did not speak TLS (plaintext HTTP answered the ClientHello)."""


class UpstreamClient:
    def __init__(self, max_sockets: int, on_log=None) -> None:
        self._limiter = SlotLimiter(max_sockets)
        self._on_log = on_log
        self._lock = threading.RLock()
        self._http_fallback_hosts: set[str] = set()
        self._legacy_tls_hosts: set[str] = set()
        self._blocked_loopback_ports: set[int] = set()
        self._last_tls = TLSInfo()

    # ------------------------------------------------------------------ state
    def set_blocked_loopback_ports(self, *ports: int) -> None:
        with self._lock:
            self._blocked_loopback_ports = {p for p in ports if p > 0}

    def _is_blocked_port(self, port: int) -> bool:
        if port <= 0:
            return False
        with self._lock:
            return port in self._blocked_loopback_ports

    def set_max_sockets(self, limit: int) -> None:
        self._limiter.set_limit(limit)

    def max_sockets(self) -> int:
        return self._limiter.limit()

    def last_tls_info(self) -> TLSInfo:
        with self._lock:
            return TLSInfo(**vars(self._last_tls))

    def reset_state(self) -> None:
        with self._lock:
            self._http_fallback_hosts.clear()
            self._legacy_tls_hosts.clear()
            self._last_tls = TLSInfo()

    def _log(self, message: str) -> None:
        if self._on_log is not None:
            self._on_log(message)

    def _set_http_fallback(self, key: str, enabled: bool) -> None:
        with self._lock:
            if enabled:
                self._http_fallback_hosts.add(key)
            else:
                self._http_fallback_hosts.discard(key)

    def _has_http_fallback(self, key: str) -> bool:
        with self._lock:
            return key in self._http_fallback_hosts

    def _set_legacy_tls(self, key: str, enabled: bool) -> None:
        with self._lock:
            if enabled:
                self._legacy_tls_hosts.add(key)
            else:
                self._legacy_tls_hosts.discard(key)

    def _prefers_legacy_tls(self, key: str) -> bool:
        with self._lock:
            return key in self._legacy_tls_hosts

    def _record_telemetry(self, info: TLSInfo) -> None:
        with self._lock:
            self._last_tls = info

    # ---------------------------------------------------------------- targets
    def _resolve_with_timeout(self, host: str) -> list[str]:
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dns")
        future = executor.submit(socket.getaddrinfo, host, None)
        try:
            infos = future.result(timeout=DNS_TIMEOUT_SECONDS)
        except (FutureTimeout, OSError):
            future.cancel()
            return []
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
        addresses: list[str] = []
        for info in infos:
            sockaddr = info[4]
            if sockaddr and sockaddr[0] not in addresses:
                addresses.append(sockaddr[0])
        return addresses

    def check_target_allowed(self, endpoint: Endpoint) -> None:
        if not self._is_blocked_port(endpoint.port):
            return
        bare_host = endpoint.bare_host
        if is_loopback_or_unspecified_host(bare_host):
            raise SelfTargetBlockedError("cannot target the bridge's own local ports")
        try:
            import ipaddress

            ipaddress.ip_address(bare_host)
            return
        except ValueError:
            pass
        for address in self._resolve_with_timeout(bare_host):
            try:
                import ipaddress

                ip = ipaddress.ip_address(address.split("%", 1)[0])
            except ValueError:
                continue
            if ip.is_loopback or ip.is_unspecified:
                raise SelfTargetBlockedError(
                    "cannot target the bridge's own local ports"
                )

    # -------------------------------------------------------------- requests
    def send_request(
        self,
        target_endpoint: str,
        preset: HardwarePreset,
        req: UpstreamRequest,
        cookie_header: str,
    ) -> tuple[UpstreamResponse, Endpoint]:
        endpoint = parse_endpoint(target_endpoint)
        host_key = endpoint.bare_host
        port_key = f"{host_key}:{endpoint.port}"

        if not endpoint.explicit_port_or_scheme and self._has_http_fallback(host_key):
            endpoint = Endpoint(
                host=endpoint.host,
                port=80,
                use_tls=False,
                explicit_port_or_scheme=False,
            )
        elif self._has_http_fallback(port_key) and not target_endpoint.strip().lower().startswith("https://"):
            endpoint = Endpoint(
                host=endpoint.host,
                port=endpoint.port,
                use_tls=False,
                explicit_port_or_scheme=endpoint.explicit_port_or_scheme,
            )

        self.check_target_allowed(endpoint)

        last_error: BaseException | None = None
        used_endpoint = endpoint
        for attempt in range(DEFAULT_MAX_RETRIES + 1):
            if not self._limiter.acquire():
                raise RuntimeError("upstream request cancelled")
            try:
                response, used_endpoint = self._execute_with_fallbacks(
                    target_endpoint, endpoint, preset, req, cookie_header
                )
                return response, used_endpoint
            except Exception as exc:  # noqa: BLE001 - classified below
                last_error = exc
            finally:
                self._limiter.release()

            if (
                attempt < DEFAULT_MAX_RETRIES
                and _is_retryable_error(last_error)
            ):
                self._log(
                    f"[RETRY {attempt + 1}/{DEFAULT_MAX_RETRIES}] {req.method} "
                    f"{redact_query(req.path)} ({last_error})"
                )
                time.sleep(RETRY_DELAY_SECONDS)
                endpoint = used_endpoint
                continue
            raise last_error

        raise last_error or RuntimeError("upstream request failed")

    def _execute_with_fallbacks(
        self,
        raw_target: str,
        endpoint: Endpoint,
        preset: HardwarePreset,
        req: UpstreamRequest,
        cookie_header: str,
    ) -> tuple[UpstreamResponse, Endpoint]:
        host_key = endpoint.bare_host
        port_key = f"{host_key}:{endpoint.port}"
        prefer_legacy = preset.prefer_legacy_tls or self._prefers_legacy_tls(port_key)

        try:
            response = self._execute_single(endpoint, prefer_legacy, req, cookie_header)
            return response, endpoint
        except SelfTargetBlockedError:
            raise
        except Exception as exc:  # noqa: BLE001 - fallback classification
            error: BaseException = exc

        # Modern ClientHello rejected by old firmware: retry with the compact
        # TLS 1.0-1.2 profile and remember it per host:port.
        if (
            endpoint.use_tls
            and not prefer_legacy
            and _is_tls_handshake_alert_or_reset(error)
        ):
            self._log(
                f"[TLS] Modern ClientHello rejected by {endpoint.authority}; "
                "switching to TLS 1.0-1.2 legacy profile"
            )
            try:
                legacy_response = self._execute_single(
                    endpoint, True, req, cookie_header
                )
                self._set_legacy_tls(port_key, True)
                return legacy_response, endpoint
            except Exception as legacy_exc:  # noqa: BLE001
                error = legacy_exc

        explicit_https = raw_target.strip().lower().startswith("https://")

        # A custom port without explicit https:// answered our ClientHello with
        # plaintext HTTP: fall back to plain HTTP on the same port.
        if endpoint.use_tls and not explicit_https and isinstance(
            error, RecordHeaderError
        ):
            self._log(
                f"[HTTP] Port {endpoint.port} on {endpoint.host} spoke plain HTTP "
                "instead of TLS; switching to HTTP"
            )
            http_endpoint = Endpoint(
                host=endpoint.host,
                port=endpoint.port,
                use_tls=False,
                explicit_port_or_scheme=endpoint.explicit_port_or_scheme,
            )
            try:
                http_response = self._execute_single(
                    http_endpoint, False, req, cookie_header
                )
                self._set_http_fallback(port_key, True)
                return http_response, http_endpoint
            except Exception:  # noqa: BLE001 - fall through to the original error
                pass

        # Default HTTPS (:443) -> HTTP (:80) fallback when nothing explicit was given.
        if (
            not endpoint.explicit_port_or_scheme
            and endpoint.use_tls
            and endpoint.port == 443
            and (
                _is_connection_refused_error(error)
                or _is_immediate_reset_error(error)
            )
        ):
            self._log(
                f"[HTTP] HTTPS on {endpoint.host}:443 refused/reset; falling back "
                "to plain HTTP on port 80"
            )
            http_endpoint = Endpoint(
                host=endpoint.host,
                port=80,
                use_tls=False,
                explicit_port_or_scheme=False,
            )
            http_response = self._execute_single(
                http_endpoint, False, req, cookie_header
            )
            self._set_http_fallback(host_key, True)
            return http_response, http_endpoint

        # A cached HTTP :80 fallback now refuses: clear cache and retry :443.
        if (
            not endpoint.explicit_port_or_scheme
            and not endpoint.use_tls
            and endpoint.port == 80
            and _is_connection_refused_error(error)
        ):
            self._set_http_fallback(host_key, False)
            self._log(
                f"[TLS] Cached HTTP port 80 refused on {endpoint.host}; retrying "
                "HTTPS on port 443"
            )
            https_endpoint = Endpoint(
                host=endpoint.host,
                port=443,
                use_tls=True,
                explicit_port_or_scheme=False,
            )
            return (
                self._execute_single(
                    https_endpoint, prefer_legacy, req, cookie_header
                ),
                https_endpoint,
            )

        raise error

    def _execute_single(
        self,
        endpoint: Endpoint,
        prefer_legacy_tls: bool,
        req: UpstreamRequest,
        cookie_header: str,
    ) -> UpstreamResponse:
        self.check_target_allowed(endpoint)

        raw_sock = dial_tcp(endpoint.bare_host, endpoint.port, CONNECT_TIMEOUT)
        try:
            if endpoint.use_tls:
                try:
                    tls_sock = wrap_tls(raw_sock, prefer_legacy_tls, CONNECT_TIMEOUT)
                except ssl.SSLError as handshake_error:
                    if _is_record_header_error(handshake_error):
                        raise RecordHeaderError(str(handshake_error)) from handshake_error
                    raise
                try:
                    self._record_telemetry(extract_tls_info(tls_sock, endpoint))
                    return exchange(
                        tls_sock, endpoint, req, cookie_header, IO_TIMEOUT
                    )
                finally:
                    try:
                        tls_sock.close()
                    except OSError:
                        pass
            self._record_telemetry(plain_http_info(endpoint))
            return exchange(raw_sock, endpoint, req, cookie_header, IO_TIMEOUT)
        finally:
            try:
                raw_sock.close()
            except OSError:
                pass


# ----------------------------------------------------------------- classifiers
def _message(exc: BaseException) -> str:
    return str(exc).lower()


def _is_connection_refused_error(exc: BaseException | None) -> bool:
    if exc is None:
        return False
    if isinstance(exc, ConnectionRefusedError):
        return True
    if getattr(exc, "errno", None) == errno.ECONNREFUSED:
        return True
    msg = _message(exc)
    return (
        "connection refused" in msg
        or "actively refused" in msg
        or "econnrefused" in msg
    )


def _is_immediate_reset_error(exc: BaseException | None) -> bool:
    if exc is None:
        return False
    if isinstance(exc, (ConnectionResetError, BrokenPipeError, EOFError)):
        return True
    if getattr(exc, "errno", None) == errno.ECONNRESET:
        return True
    msg = _message(exc)
    return (
        "connection reset" in msg
        or "forcibly closed" in msg
        or "econnreset" in msg
        or "unexpected eof" in msg
    )


def _is_record_header_error(exc: BaseException | None) -> bool:
    if exc is None:
        return False
    if isinstance(exc, RecordHeaderError):
        return True
    if isinstance(exc, ssl.SSLError):
        reason = getattr(exc, "reason", "") or ""
        msg = _message(exc)
        return (
            reason in ("WRONG_VERSION_NUMBER", "HTTP_REQUEST", "UNKNOWN_PROTOCOL")
            or "wrong version number" in msg
            or "http request" in msg
            or "unknown protocol" in msg
            or "does not look like a tls handshake" in msg
        )
    return False


def _is_tls_handshake_alert_or_reset(exc: BaseException | None) -> bool:
    if exc is None or _is_connection_refused_error(exc):
        return False
    if isinstance(exc, SelfTargetBlockedError):
        return False
    if _is_record_header_error(exc):
        return False
    if isinstance(exc, ssl.SSLError):
        return True
    msg = _message(exc)
    return (
        "tls:" in msg
        or "remote error:" in msg
        or "handshake" in msg
        or _is_immediate_reset_error(exc)
    )


def _is_retryable_error(exc: BaseException | None) -> bool:
    if exc is None or _is_connection_refused_error(exc):
        return False
    if isinstance(exc, SelfTargetBlockedError):
        return False
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    return _is_immediate_reset_error(exc) or "timed out" in _message(exc)


def to_record_header_error(exc: ssl.SSLError) -> RecordHeaderError:
    return RecordHeaderError(str(exc))
