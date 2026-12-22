"""Lifecycle tests: ports, instance reuse, tab lifetime, quit flow and
clean shutdown."""

from __future__ import annotations

import http.client
import socket
import time
import urllib.parse

import pytest

from bridge.lifecycle import BridgeProcess, BridgeRuntime, RuntimeOptions, stop_error
from bridge.ports import (
    NoAvailablePortError,
    close_sockets,
    is_existing_proxy,
    listen_control_with_fallback,
    listen_with_fallback,
)
from bridge.tab_lifetime import TabLifetime
from tests.conftest import free_port, http_request


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def occupy_port(port: int = 0, host: str = "127.0.0.1") -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family)
    sock.bind((host, port))
    sock.listen(8)
    return sock


def start_runtime(port=None, target="http://127.0.0.1:1", gui_opener=False, startup_timeout=0.0):
    runtime = BridgeRuntime(
        RuntimeOptions(
            port=port or free_port(),
            target=target,
            startup_timeout=startup_timeout,
            register_gui_opener=gui_opener,
        )
    )
    assert runtime.start()
    return runtime


def open_stream(url: str, host: str | None = None, sec_fetch_site: str | None = None):
    parsed = urllib.parse.urlsplit(url)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=10)
    headers = {}
    if host:
        headers["Host"] = host
    if sec_fetch_site:
        headers["Sec-Fetch-Site"] = sec_fetch_site
    path = parsed.path + (("?" + parsed.query) if parsed.query else "")
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    return connection, response


def scrape_quit_token(page: str) -> str:
    marker = 'name="token" value="'
    index = page.find(marker)
    assert index >= 0, "confirmation omitted its token"
    rest = page[index + len(marker) :]
    token = rest.split('"', 1)[0]
    assert token
    return token


# --------------------------------------------------------------------------
# Ports & instance reuse
# --------------------------------------------------------------------------
def test_listen_with_fallback_picks_next_free_port():
    occupant = occupy_port()
    try:
        base = occupant.getsockname()[1]
        listeners, bound, existing, _ = listen_with_fallback(base)
        try:
            assert not existing
            assert bound > base
        finally:
            close_sockets(listeners or [])
    finally:
        occupant.close()


def test_listen_detects_existing_bridge():
    runtime = start_runtime()
    try:
        port = runtime.process.proxy_port()
        listeners, found_port, existing, control_port = listen_with_fallback(port)
        close_sockets(listeners or [])
        assert existing
        assert found_port == port
        assert control_port == runtime.process.control_port()
    finally:
        runtime.shutdown()


def test_existing_bridge_reused_after_preferred_port_frees():
    occupant = occupy_port()
    preferred = occupant.getsockname()[1]
    first = None
    second = None
    try:
        first = start_runtime(port=preferred)
        assert first.process.proxy_port() != preferred
        assert first.process.requested_port() == preferred
        occupant.close()
        occupant = None
        second = BridgeRuntime(RuntimeOptions(port=preferred))
        assert second.start() is False
        assert second.process.reused_bridge()
        assert second.process.proxy_port() == first.process.proxy_port()
        assert second.process.control_port() == first.process.control_port()
    finally:
        if occupant is not None:
            occupant.close()
        if second is not None:
            second.shutdown()
        if first is not None:
            first.shutdown()


def test_ipv6_shadowed_port_skipped():
    try:
        shadow = occupy_port(0, "::1")
    except OSError:
        pytest.skip("IPv6 loopback unavailable")
    try:
        shadowed = shadow.getsockname()[1]
        probe = socket.socket()
        try:
            probe.bind(("127.0.0.1", shadowed))
        except OSError:
            pytest.skip(f"127.0.0.1:{shadowed} not free on this host")
        probe.close()

        listeners, bound, existing, _ = listen_with_fallback(shadowed)
        close_sockets(listeners or [])
        assert not existing
        assert bound != shadowed

        if shadowed > 100:
            control_listeners, control_port = listen_control_with_fallback(
                shadowed - 100
            )
            close_sockets(control_listeners)
            assert control_port != shadowed
    finally:
        shadow.close()


def test_no_available_port_error_message():
    occupant = occupy_port(65535)
    try:
        with pytest.raises(NoAvailablePortError) as excinfo:
            BridgeProcess(65535)
        assert "no available proxy port in range 65535–65535" in str(excinfo.value)
    finally:
        occupant.close()


def test_launch_urls_and_identity():
    runtime = start_runtime()
    try:
        process = runtime.process
        proxy_port = process.proxy_port()
        control_port = process.control_port()
        assert process.launch_url(False) == f"http://localhost:{control_port}/_bridge"
        assert process.launch_url(True) == f"http://localhost:{proxy_port}/"
        assert process.ports() == (proxy_port, control_port)
    finally:
        runtime.shutdown()


# --------------------------------------------------------------------------
# Tab lifetime
# --------------------------------------------------------------------------
def test_interactive_launch_stops_if_no_opener_connects(monkeypatch):
    stopped = []
    tabs = TabLifetime(0.15, lambda: stopped.append(True))
    try:
        time.sleep(0.4)
        assert stopped
    finally:
        tabs.close()


def test_manual_launch_waits_for_an_opener():
    stopped = []
    tabs = TabLifetime(0.0, lambda: stopped.append(True))
    try:
        time.sleep(0.3)
        assert not stopped
        end_tab = tabs.connect()
        end_tab()
        time.sleep(4.4)
        assert stopped
    finally:
        tabs.close()


def test_last_tab_controls_shutdown(monkeypatch):
    import bridge.tab_lifetime as tab_module

    monkeypatch.setattr(tab_module, "TAB_RECONNECT_GRACE", 0.2)
    stopped = []
    tabs = TabLifetime(10.0, lambda: stopped.append(True))
    try:
        end_first = tabs.connect()
        end_second = tabs.connect()
        end_first()
        time.sleep(0.4)
        assert not stopped

        end_second()
        time.sleep(0.1)
        end_reload = tabs.connect()
        time.sleep(0.4)
        assert not stopped

        end_reload()
        time.sleep(0.4)
        assert stopped
    finally:
        tabs.close()


def test_opener_stream_close_stops_bridge(monkeypatch):
    import bridge.tab_lifetime as tab_module

    monkeypatch.setattr(tab_module, "TAB_RECONNECT_GRACE", 0.2)
    runtime = start_runtime()
    try:
        control_port = runtime.process.control_port()
        connection, response = open_stream(
            f"http://localhost:{control_port}/_bridge/events?opener=1",
            sec_fetch_site="same-origin",
        )
        assert response.status == 200
        assert response.getheader("Content-Type") == "text/event-stream"
        line = response.fp.readline().decode()
        assert line.startswith("data: ")
        response.close()
        connection.close()
        assert runtime.process.wait(timeout=5.0)
    finally:
        runtime.shutdown()


def test_rejected_opener_stream_does_not_register_tab(monkeypatch):
    import bridge.tab_lifetime as tab_module

    monkeypatch.setattr(tab_module, "TAB_RECONNECT_GRACE", 0.2)
    runtime = start_runtime()
    try:
        control_port = runtime.process.control_port()
        connection, response = open_stream(
            f"http://127.0.0.1:{control_port}/_bridge/events?opener=1",
            host=f"evil.example:{control_port}",
            sec_fetch_site="same-origin",
        )
        response.read()
        assert response.status == 404
        connection.close()
        time.sleep(0.8)
        assert not runtime.process.stop_signal().is_set()
    finally:
        runtime.shutdown()


# --------------------------------------------------------------------------
# Quit flow
# --------------------------------------------------------------------------
def test_quit_requires_host_origin_and_token():
    runtime = start_runtime()
    try:
        control_port = runtime.process.control_port()
        host = f"127.0.0.1:{control_port}"
        origin = f"http://{host}"

        page = http_request(f"{origin}/quit?lang=ar", headers={"Host": host})
        assert page.status == 200
        assert "frame-ancestors 'none'" in page.header("Content-Security-Policy")
        document = page.body.decode()
        assert '<meta name="color-scheme" content="light dark">' in document
        assert f"{origin}/_bridge?lang=ar" in document
        token = scrape_quit_token(document)

        cases = [
            ("evil rebinding host", "evil.example:12345", origin, "same-origin", token, 404),
            ("wrong loopback port", "localhost:8080", origin, "same-origin", token, 404),
            ("mismatched loopback origin", host, f"http://localhost:{control_port}", "same-origin", token, 403),
            ("proxy origin", host, "http://127.0.0.1:8080", "same-site", token, 403),
            ("external origin", host, "https://example.org", "cross-site", token, 403),
            ("cross-site sec-fetch-site", host, origin, "cross-site", token, 403),
            ("missing origin", host, "", "same-origin", token, 403),
            ("invalid token", host, origin, "same-origin", "different-token", 403),
            ("authorized", host, origin, "same-origin", token, 200),
        ]
        for name, host_header, origin_header, sec_fetch_site, posted_token, expected in cases:
            headers = {
                "Host": host_header,
                "Sec-Fetch-Site": sec_fetch_site,
                "Content-Type": "application/x-www-form-urlencoded",
            }
            if origin_header:
                headers["Origin"] = origin_header
            response = http_request(
                f"{origin}/quit",
                method="POST",
                headers=headers,
                body=urllib.parse.urlencode({"token": posted_token}).encode(),
            )
            assert response.status == expected, name
            if expected == 200:
                assert "router_help stopped" in response.body.decode()
        assert runtime.process.stop_signal().is_set()
        assert runtime.process.stop_reason() is None
    finally:
        runtime.shutdown()


def test_quit_closes_event_streams_and_listeners():
    runtime = start_runtime()
    control_port = runtime.process.control_port()
    proxy_port = runtime.process.proxy_port()
    host = f"127.0.0.1:{control_port}"
    origin = f"http://{host}"

    confirmation = http_request(f"{origin}/quit?lang=ar", headers={"Host": host})
    token = scrape_quit_token(confirmation.body.decode())

    opener_connection, opener_stream = open_stream(
        f"http://localhost:{control_port}/_bridge/events?opener=1",
        sec_fetch_site="same-origin",
    )
    quit_connection, quit_stream = open_stream(
        f"{origin}/quit/events", host=host, sec_fetch_site="same-origin"
    )
    assert quit_stream.status == 200
    assert quit_stream.getheader("Content-Type") == "text/event-stream"

    response = http_request(
        f"{origin}/quit",
        method="POST",
        headers={
            "Host": host,
            "Origin": origin,
            "Sec-Fetch-Site": "same-origin",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        body=urllib.parse.urlencode({"token": token}).encode(),
    )
    assert response.status == 200
    assert runtime.process.stop_signal().is_set()

    runtime.shutdown()
    # Streams end with the bridge.
    assert opener_stream.read() is not None
    assert quit_stream.read() is not None
    opener_connection.close()
    quit_connection.close()

    for port in (proxy_port, control_port):
        with pytest.raises(OSError):
            probe = socket.create_connection(("127.0.0.1", port), timeout=0.5)
            probe.close()


def test_stop_error_mapping():
    assert stop_error(None) is None
    error = stop_error(RuntimeError("listener failure"))
    assert str(error) == "router_help stopped unexpectedly: listener failure"


def test_serve_failure_is_reported_through_stop_signal():
    runtime = start_runtime()
    try:
        class FailingServer:
            def serve_forever(self, poll_interval=0.1):
                raise OSError("listener failure")

        runtime._serve(FailingServer())
        assert runtime.process.stop_signal().is_set()
        reason = runtime.process.stop_reason()
        assert reason is not None
        assert "listener failure" in str(reason)
    finally:
        runtime.shutdown()


def test_second_instance_reuses_running_bridge():
    first = start_runtime()
    try:
        second = BridgeRuntime(RuntimeOptions(port=first.process.requested_port()))
        assert second.start() is False
        assert second.process.reused_bridge()
        second.shutdown()
        # The first bridge is still alive.
        ping = http_request(
            f"http://localhost:{first.process.proxy_port()}/_bridge/api/ping",
            headers={"Host": f"localhost:{first.process.proxy_port()}"},
        )
        assert ping.status == 200
        assert ping.header("X-Legacy-Router-Proxy") == "1"
    finally:
        first.shutdown()


def test_existing_proxy_probe_headers():
    runtime = start_runtime()
    try:
        port = runtime.process.proxy_port()
        found, control = is_existing_proxy(port, port, True)
        assert found
        assert control == runtime.process.control_port()
    finally:
        runtime.shutdown()
