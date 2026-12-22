"""Device profile state machine.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from devices.models import Endpoint, parse_endpoint, validate_target
from devices.profiles import HardwarePreset, find_preset
from sessions.session_manager import SessionStore
from transport.certificates import TLSInfo
from transport.client import UpstreamClient
from transport.http_wire import UpstreamRequest, UpstreamResponse

MAX_CACHED_ASSETS = 128


@dataclass
class CachedAsset:
    mime_type: str
    body: bytes


@dataclass
class ProfileSnapshot:
    target: str
    preset: HardwarePreset
    cached_assets: int
    cookie_count: int
    max_sockets: int
    tls: TLSInfo


@dataclass(frozen=True)
class ForwardConfig:
    target: str
    preset: HardwarePreset


class DeviceProfile:
    def __init__(
        self,
        target: str,
        preset: HardwarePreset,
        proxy_port: int,
        control_port: int,
        log,
    ) -> None:
        self._lock = threading.RLock()
        self._target = target
        self._preset = preset
        self._sessions = SessionStore()
        self._static_cache: dict[str, CachedAsset] = {}
        self._log = log
        self._client = UpstreamClient(preset.max_concurrent_sockets, log)
        self._client.set_blocked_loopback_ports(proxy_port, control_port)

    # ------------------------------------------------------------------ state
    def reset(self) -> list[str]:
        evicted = self.active_jar().clear()
        with self._lock:
            self._static_cache = {}
        self._client.reset_state()
        return evicted

    def switch_to(self, raw_target: str, preset_id: str) -> None:
        new_endpoint = validate_target(raw_target)
        self._client.check_target_allowed(new_endpoint)
        trimmed = raw_target.strip()

        with self._lock:
            old_endpoint = parse_endpoint(self._target)
            old_preset_id = self._preset.id
            if preset_id:
                self._preset = find_preset(preset_id)
            self._target = trimmed
            if (
                old_endpoint.host != new_endpoint.host
                or old_endpoint.port != new_endpoint.port
                or old_endpoint.scheme != new_endpoint.scheme
                or old_preset_id != self._preset.id
            ):
                self._static_cache = {}
            existing_jar = self._sessions.peek(new_endpoint.bare_host)
            if existing_jar is not None:
                existing_jar.set_seed_huawei(self._preset.seed_huawei_cookies)
            max_sockets = self._preset.max_concurrent_sockets
            preset_name = self._preset.name

        self._client.set_max_sockets(max_sockets)
        self._log(
            f"[TARGET] {new_endpoint.url} (Preset: {preset_name}, "
            f"Max Sockets: {max_sockets})"
        )

    def check_target_allowed(self, raw_target: str) -> None:
        endpoint = parse_endpoint(raw_target)
        self._client.check_target_allowed(endpoint)

    def set_blocked_loopback_ports(self, proxy_port: int, control_port: int) -> None:
        self._client.set_blocked_loopback_ports(proxy_port, control_port)

    # ------------------------------------------------------------- cookie jars
    def active_jar(self):
        with self._lock:
            host_key = parse_endpoint(self._target).bare_host
            seed = self._preset.seed_huawei_cookies
        return self._sessions.get_or_create(host_key, seed)

    # ---------------------------------------------------------------- reading
    def snapshot(self) -> ProfileSnapshot:
        with self._lock:
            target = self._target
            preset = self._preset
            cache_count = len(self._static_cache)
        host_key = parse_endpoint(target).bare_host
        cookie_count = self._sessions.count(host_key)
        return ProfileSnapshot(
            target=target,
            preset=preset,
            cached_assets=cache_count,
            cookie_count=cookie_count,
            max_sockets=self._client.max_sockets(),
            tls=self._client.last_tls_info(),
        )

    def forward_state(self) -> ForwardConfig:
        with self._lock:
            return ForwardConfig(target=self._target, preset=self._preset)

    def cached_asset(self, key: str) -> CachedAsset | None:
        with self._lock:
            return self._static_cache.get(key)

    def cache_asset(self, key: str, asset: CachedAsset) -> None:
        with self._lock:
            if len(self._static_cache) < MAX_CACHED_ASSETS:
                self._static_cache[key] = asset

    # --------------------------------------------------------------- upstream
    def send_request(
        self, req: UpstreamRequest, cookie_header: str
    ) -> tuple[UpstreamResponse, Endpoint]:
        forward = self.forward_state()
        return self._client.send_request(
            forward.target, forward.preset, req, cookie_header
        )
