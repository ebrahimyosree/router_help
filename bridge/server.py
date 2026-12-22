"""Shared control-plane state, log ring and SSE fan-out.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from devices.models import parse_endpoint
from devices.profiles import BUILTIN_PRESETS, HardwarePreset, find_preset
from devices.registry import DeviceProfile
from transport.certificates import TLSInfo

MAX_LOG_ENTRIES = 200


@dataclass
class StateSnapshot:
    proxy_port: int
    target: str
    resolved_target: str
    preset: str
    presets: list[HardwarePreset]
    detected_gateway: str
    max_sockets: int
    cached_assets: int
    cookie_count: int
    tls: TLSInfo
    logs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "proxyPort": self.proxy_port,
            "target": self.target,
            "resolvedTarget": self.resolved_target,
            "preset": self.preset,
            "presets": [preset.to_dict() for preset in self.presets],
            "detectedGateway": self.detected_gateway,
            "maxSockets": self.max_sockets,
            "cachedAssets": self.cached_assets,
            "cookieCount": self.cookie_count,
            "tls": self.tls.to_dict(),
            "logs": list(self.logs),
        }


@dataclass
class ServerOptions:
    proxy_port: int = 8080
    control_port: int = 8180
    requested_port: int = 8080
    initial_target: str = ""
    initial_preset_id: str = "auto"
    detected_gateway: str = ""
    on_stdout_log: object | None = None
    quit_url: str = ""
    stopping: threading.Event | None = None


class Server:
    """Control plane + device plane shared state."""

    def __init__(self, options: ServerOptions) -> None:
        self._lock = threading.RLock()
        preset = find_preset(options.initial_preset_id)
        gateway = (options.detected_gateway or "").strip() or "192.168.1.1"
        target = (options.initial_target or "").strip()
        if not target:
            target = preset.default_endpoint or gateway
        port = options.proxy_port if options.proxy_port > 0 else 8080

        self._proxy_port = port
        self._control_port = options.control_port
        self._requested_port = options.requested_port
        self._detected_gateway = gateway
        self._logs: list[str] = []
        self._sse_subscribers: set = set()
        self._on_stdout_log = options.on_stdout_log
        self._quit_url = options.quit_url
        self._stopping = options.stopping
        self._profile = DeviceProfile(
            target, preset, port, options.control_port, self.append_log
        )

    # -------------------------------------------------------------- accessors
    @property
    def profile(self) -> DeviceProfile:
        return self._profile

    def proxy_port(self) -> int:
        with self._lock:
            return self._proxy_port

    def control_port(self) -> int:
        with self._lock:
            return self._control_port

    def requested_port(self) -> int:
        with self._lock:
            return self._requested_port

    def detected_gateway(self) -> str:
        with self._lock:
            return self._detected_gateway

    def set_detected_gateway(self, gateway: str) -> None:
        with self._lock:
            self._detected_gateway = gateway

    def quit_url(self) -> str:
        return self._quit_url

    def stopping_event(self) -> threading.Event | None:
        return self._stopping

    # ---------------------------------------------------------------- actions
    def update_target(self, raw_target: str, preset_id: str) -> None:
        self._profile.switch_to(raw_target, preset_id)

    def check_target_allowed(self, raw_target: str) -> None:
        self._profile.check_target_allowed(raw_target)

    def snapshot(self) -> StateSnapshot:
        with self._lock:
            port = self._proxy_port
            gateway = self._detected_gateway
            logs = list(self._logs)
        profile = self._profile.snapshot()
        endpoint = parse_endpoint(profile.target)
        return StateSnapshot(
            proxy_port=port,
            target=profile.target,
            resolved_target=endpoint.url,
            preset=profile.preset.id,
            presets=list(BUILTIN_PRESETS),
            detected_gateway=gateway,
            max_sockets=profile.max_sockets,
            cached_assets=profile.cached_assets,
            cookie_count=profile.cookie_count,
            tls=profile.tls,
            logs=logs,
        )

    def append_log(self, message: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        with self._lock:
            self._logs.append(line)
            if len(self._logs) > MAX_LOG_ENTRIES:
                self._logs = self._logs[-MAX_LOG_ENTRIES:]
            on_out = self._on_stdout_log
        if on_out is not None:
            on_out(line)
        self.notify_subscribers()

    def clear_logs(self) -> None:
        with self._lock:
            self._logs = []
        self.notify_subscribers()

    # -------------------------------------------------------------------- SSE
    def subscribe_sse(self):
        import queue

        channel: queue.Queue = queue.Queue(maxsize=1)
        with self._lock:
            self._sse_subscribers.add(channel)
        return channel

    def unsubscribe_sse(self, channel) -> None:
        with self._lock:
            self._sse_subscribers.discard(channel)

    def notify_subscribers(self) -> None:
        import queue

        with self._lock:
            subscribers = list(self._sse_subscribers)
        for channel in subscribers:
            try:
                channel.put_nowait(1)
            except queue.Full:
                pass
