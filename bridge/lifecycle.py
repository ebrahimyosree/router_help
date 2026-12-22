"""Bridge process and runtime lifecycle.
"""

from __future__ import annotations

import ctypes
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from bridge.control_server import ControlPlane
from bridge.device_proxy import DevicePlane
from bridge.http_support import server_from_bound_socket
from bridge.ports import (
    close_sockets,
    listen_control_with_fallback,
    listen_with_fallback,
    valid_proxy_port,
)
from bridge.quit_handler import QUIT_PATH, QuitHandler
from bridge.server import Server, ServerOptions
from bridge.tab_lifetime import TabLifetime


@dataclass
class BridgeIdentity:
    requested_port: int = 8080
    proxy_port: int = 0
    control_port: int = 0


class BridgeProcess:
    """Owns port fallback, both local origins, instance reuse and opener registration."""

    def __init__(self, requested_port: int, startup_timeout: float = 0.0) -> None:
        self._lock = threading.RLock()
        self._identity = BridgeIdentity(requested_port=valid_proxy_port(requested_port))
        self._proxy_listeners: list = []
        self._control_listeners: list = []
        self._reused = False
        self._tabs: TabLifetime | None = None

        self._stop_event = threading.Event()
        self._stop_reason: BaseException | None = None
        self._stop_lock = threading.Lock()
        self._stopping = threading.Event()

        unlock = lock_startup(self._identity.requested_port)
        try:
            listeners, port, existing, existing_control = listen_with_fallback(
                self._identity.requested_port
            )
            self._identity.proxy_port = port
            if existing:
                opener_port = existing_control
                if opener_port <= 0:
                    opener_port = port
                self._reused = True
                self._identity.control_port = opener_port
                return

            try:
                control_listeners, control_port = listen_control_with_fallback(port)
            except OSError:
                close_sockets(listeners or [])
                raise
            self._proxy_listeners = listeners or []
            self._control_listeners = control_listeners
            self._identity.control_port = control_port
            self._tabs = TabLifetime(startup_timeout, lambda: self.stop(None))
        finally:
            unlock()

    # ---------------------------------------------------------------- identity
    def proxy_port(self) -> int:
        return self._identity.proxy_port

    def control_port(self) -> int:
        return self._identity.control_port

    def requested_port(self) -> int:
        return self._identity.requested_port

    def reused_bridge(self) -> bool:
        return self._reused

    def listeners(self) -> tuple[list, list]:
        return self._proxy_listeners, self._control_listeners

    def ports(self) -> tuple[int, int]:
        return self._identity.proxy_port, self._identity.control_port

    def opener_url(self) -> str:
        from bridge.security import opener_url

        return opener_url("localhost", self._identity.control_port, "")

    def launch_url(self, open_router: bool) -> str:
        if open_router:
            return f"http://localhost:{self._identity.proxy_port}/"
        return self.opener_url()

    # ----------------------------------------------------------------- stopping
    def stop(self, error: BaseException | None = None) -> None:
        """Request shutdown. The first caller wins."""
        with self._stop_lock:
            if self._stop_event.is_set():
                return
            self._stop_reason = error
            self._stop_event.set()

    def stop_signal(self) -> threading.Event:
        return self._stop_event

    def stop_reason(self) -> BaseException | None:
        return self._stop_reason

    def wait(self, timeout: float | None = None) -> bool:
        return self._stop_event.wait(timeout)

    def stream_stop(self) -> threading.Event:
        return self._stopping

    # ------------------------------------------------------------- opener tabs
    def register_opener(self):
        if self._tabs is None:
            return lambda: None
        return self._tabs.connect()

    def end_streams(self) -> None:
        if self._tabs is not None:
            self._tabs.close()
        self._stopping.set()

    # ---------------------------------------------------------------- cleanup
    def close_bound_listeners(self) -> None:
        close_sockets(self._proxy_listeners)
        close_sockets(self._control_listeners)

    def close(self) -> None:
        self.end_streams()
        self.close_bound_listeners()


def stop_error(reason: BaseException | None) -> BaseException | None:
    """Map the stop reason onto the launch result message."""
    if reason is None:
        return None
    return RuntimeError(f"router_help stopped unexpectedly: {reason}")


@dataclass
class RuntimeOptions:
    port: int = 8080
    target: str = ""
    preset: str = "auto"
    startup_timeout: float = 0.0
    on_stdout_log: object | None = None
    register_gui_opener: bool = False
    detected_gateway: str | None = None


@dataclass
class BridgeRuntime:
    """Combines a BridgeProcess with the two HTTP planes and their servers."""

    options: RuntimeOptions
    process: BridgeProcess = field(init=False)
    server: Server | None = field(init=False, default=None)
    quit_handler: QuitHandler | None = field(init=False, default=None)
    control_plane: ControlPlane | None = field(init=False, default=None)
    device_plane: DevicePlane | None = field(init=False, default=None)
    _http_servers: list = field(init=False, default_factory=list)
    _threads: list[threading.Thread] = field(init=False, default_factory=list)
    _gui_end_tab: object | None = field(init=False, default=None)
    _started: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        self.process = BridgeProcess(self.options.port, self.options.startup_timeout)

    # ------------------------------------------------------------------ start
    def start(self) -> bool:
        """Start both planes. Returns False when an existing bridge was reused."""
        if self._started:
            return True
        if self.process.reused_bridge():
            return False

        from devices.gateway import detect_default_gateway

        gateway = self.options.detected_gateway
        if gateway is None:
            gateway = detect_default_gateway()

        proxy_port = self.process.proxy_port()
        control_port = self.process.control_port()
        self.server = Server(
            ServerOptions(
                proxy_port=proxy_port,
                control_port=control_port,
                requested_port=self.process.requested_port(),
                initial_target=self.options.target,
                initial_preset_id=self.options.preset,
                detected_gateway=gateway,
                on_stdout_log=self.options.on_stdout_log,
                quit_url=QUIT_PATH,
                stopping=self.process.stream_stop(),
            )
        )
        self.quit_handler = QuitHandler(control_port, self.process)
        self.control_plane = ControlPlane(
            self.server,
            self.quit_handler,
            register_opener=self.process.register_opener,
        )
        self.device_plane = DevicePlane(self.server)

        proxy_listeners, control_listeners = self.process.listeners()
        for sock in proxy_listeners:
            self._http_servers.append(server_from_bound_socket(sock, self.device_plane))
        for sock in control_listeners:
            self._http_servers.append(server_from_bound_socket(sock, self.control_plane))

        for http_server in self._http_servers:
            thread = threading.Thread(
                target=self._serve,
                args=(http_server,),
                name=f"bridge-http-{http_server.server_port}",
                daemon=True,
            )
            thread.start()
            self._threads.append(thread)

        if self.options.register_gui_opener:
            self._gui_end_tab = self.process.register_opener()
        self._started = True
        return True

    def _serve(self, http_server) -> None:
        try:
            http_server.serve_forever(poll_interval=0.1)
        except BaseException as error:  # noqa: BLE001 - reported through the stop signal
            if not self.process.stop_signal().is_set():
                self.process.stop(error)

    # ------------------------------------------------------------------ state
    def is_running(self) -> bool:
        return self._started and not self.process.stop_signal().is_set()

    def ports(self) -> tuple[int, int]:
        return self.process.ports()

    # --------------------------------------------------------------- shutdown
    def shutdown(self) -> None:
        if not self._started and not self.process.reused_bridge():
            return
        self.process.end_streams()
        if self._gui_end_tab is not None:
            try:
                self._gui_end_tab()
            except Exception:  # noqa: BLE001 - shutdown must continue
                pass
            self._gui_end_tab = None
        for http_server in self._http_servers:
            try:
                http_server.shutdown()
            except Exception:  # noqa: BLE001
                pass
        for http_server in self._http_servers:
            try:
                http_server.server_close()
            except Exception:  # noqa: BLE001
                pass
        deadline = time.monotonic() + 1.0
        for thread in self._threads:
            remaining = deadline - time.monotonic()
            if remaining > 0:
                thread.join(remaining)
        self._http_servers = []
        self._threads = []
        self.process.close_bound_listeners()
        self._started = False


# ---------------------------------------------------------------------------
# Startup lock: serializes concurrent launches for the same port. Windows
# uses a named mutex; other platforms use a file lock with the same guarantee.
# ---------------------------------------------------------------------------
def lock_startup(port: int):
    if sys.platform == "win32":
        return _lock_startup_windows(port)
    return _lock_startup_posix(port)


def _lock_startup_posix(port: int):
    import fcntl

    lock_path = Path(tempfile_directory()) / f"legacy-router-opener-{port}.lock"
    handle = open(lock_path, "a+")
    deadline = time.monotonic() + 10.0
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.monotonic() >= deadline:
                handle.close()
                raise OSError(f"could not acquire startup lock for port {port}")
            time.sleep(0.05)

    def unlock() -> None:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    return unlock


def _lock_startup_windows(port: int):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, f"Local\\LegacyRouterOpener-{port}")
    if not handle:
        raise OSError(f"coordinate startup: could not create mutex for port {port}")
    wait_result = kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 10000)
    # WAIT_OBJECT_0 = 0, WAIT_ABANDONED = 0x80
    if wait_result not in (0, 0x80):
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        raise OSError(
            f"could not wait for another launch on port {port} "
            f"(Windows status {wait_result})"
        )

    def unlock() -> None:
        kernel32.ReleaseMutex(ctypes.c_void_p(handle))
        kernel32.CloseHandle(ctypes.c_void_p(handle))

    return unlock


def tempfile_directory() -> str:

    return tempfile.gettempdir()
