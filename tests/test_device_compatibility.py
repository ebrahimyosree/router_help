"""Port of ``desktop/internal/proxy/device_compatibility_test.go``.

Every built-in hardware preset must support an authenticated browser-style
navigation against a simulated admin page (login → redirect → settings →
next page), with the session living entirely in the bridge's server-side jar,
and the session must be cleared by the reset API.
"""

from __future__ import annotations

import ssl
import urllib.parse

import pytest

from devices.profiles import BUILTIN_PRESETS
from tests.conftest import (
    MockDevice,
    http_request,
    make_handler,
    running_bridge,
    server_context,
)

SIMULATED_SESSION_ID = "fixture-session"

FIXTURES = {
    "auto": (ssl.TLSVersion.TLSv1, ""),
    "huawei-zte": (ssl.TLSVersion.TLSv1, ""),
    "idrac": (ssl.TLSVersion.TLSv1, "fixture-idrac"),
    "ilo": (ssl.TLSVersion.TLSv1_2, "fixture-ilo"),
    "apc": (ssl.TLSVersion.TLSv1_2, ""),
    "cisco-hp": (None, "fixture-switch"),
    "printer-nas": (None, ""),
}


def simulated_admin_page(tls_version, redirect_host, tmp_path, cert_pair):
    def login(handler):
        length = int(handler.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(handler.rfile.read(length).decode())
        if form.get("password", [""])[0] != "fixture-password":
            handler.send_response(401)
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        handler.send_response(303)
        handler.send_header(
            "Set-Cookie",
            f"device_session={SIMULATED_SESSION_ID}; Path=/login; Secure; "
            "HttpOnly; SameSite=None",
        )
        host = redirect_host or handler.headers.get("Host")
        handler.send_header("Location", f"https://{host}/settings")
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    def make_page(heading):
        def page(handler):
            cookie = handler.headers.get("Cookie") or ""
            if f"device_session={SIMULATED_SESSION_ID}" not in cookie:
                handler.send_response(401)
                body = b"sign in first"
                handler.send_header("Content-Type", "text/plain")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                handler.wfile.write(body)
                return
            body = heading.encode()
            handler.send_response(200)
            handler.send_header("Content-Type", "text/html; charset=utf-8")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)

        return page

    routes = {
        ("POST", "/login"): login,
        ("GET", "/login"): login,
        ("GET", "/settings"): make_page("<h1>Device settings</h1>"),
        ("GET", "/settings/network"): make_page("<h1>Network settings</h1>"),
    }
    context = None
    if tls_version is not None:
        cert_path, key_path = cert_pair
        context = server_context(
            cert_path,
            key_path,
            tls_version,
            tls_version,
            "AES128-SHA:@SECLEVEL=0",
        )
    return MockDevice(make_handler(routes), tls_context=context)


@pytest.mark.parametrize("preset", BUILTIN_PRESETS, ids=lambda preset: preset.id)
def test_presets_preserve_authenticated_navigation(preset, tmp_path, cert_pair):
    tls_version, redirect_host = FIXTURES[preset.id]
    device = simulated_admin_page(tls_version, redirect_host, tmp_path, cert_pair)
    try:
        with running_bridge(target=device.url()) as runtime:
            proxy = f"http://127.0.0.1:{runtime.process.proxy_port()}"
            control = f"http://127.0.0.1:{runtime.process.control_port()}"

            import json

            config = http_request(
                control + "/_bridge/api/config",
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Origin": control,
                    "Sec-Fetch-Site": "same-origin",
                },
                body=json.dumps({"target": device.url(), "preset": preset.id}).encode(),
            )
            assert config.status == 200
            assert json.loads(config.body)["preset"] == preset.id

            assert http_request(proxy + "/settings").status == 401

            login = http_request(
                proxy + "/login",
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                body=urllib.parse.urlencode({"password": "fixture-password"}).encode(),
            )
            assert login.status == 303
            location = login.header("Location")
            assert location.startswith(proxy), (
                f"device redirect escaped the local bridge: {location}"
            )
            settings = http_request(location)
            assert settings.status == 200
            assert b"<h1>Device settings</h1>" in settings.body

            network = http_request(proxy + "/settings/network")
            assert network.status == 200
            assert b"<h1>Network settings</h1>" in network.body

            state = http_request(control + "/_bridge/api/state")
            state_text = state.body.decode()
            assert SIMULATED_SESSION_ID not in state_text
            assert "[COOKIE] Session saved" in state_text

            reset = http_request(
                control + "/_bridge/api/reset",
                method="POST",
                headers={"Origin": control, "Sec-Fetch-Site": "same-origin"},
            )
            assert reset.status == 200
            assert http_request(proxy + "/settings/network").status == 401
    finally:
        device.close()
