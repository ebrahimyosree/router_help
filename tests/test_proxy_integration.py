"""End-to-end proxy tests: legacy TLS, HTTP fallback, control API, origin
separation, caching and response rewriting."""

from __future__ import annotations

import json
import ssl
import threading

from tests.conftest import (
    MockDevice,
    http_request,
    make_handler,
    running_bridge,
    server_context,
)


def proxy_url(runtime, path="/"):
    return f"http://127.0.0.1:{runtime.process.proxy_port()}{path}"


def control_url(runtime, path="/_bridge"):
    return f"http://127.0.0.1:{runtime.process.control_port()}{path}"


def control_origin(runtime):
    return f"http://127.0.0.1:{runtime.process.control_port()}"


def control_post(runtime, path, body=b"", headers=None, method="POST"):
    origin = control_origin(runtime)
    merged = {
        "Content-Type": "application/json",
        "Origin": origin,
        "Sec-Fetch-Site": "same-origin",
    }
    merged.update(headers or {})
    return http_request(origin + path, method=method, headers=merged, body=body)


def test_end_to_end_legacy_tls10_and_static_caching(tmp_path, cert_pair):
    cert_path, key_path = cert_pair
    context = server_context(
        cert_path,
        key_path,
        ssl.TLSVersion.TLSv1,
        ssl.TLSVersion.TLSv1,
        "AES128-SHA:@SECLEVEL=0",
    )
    gif_payload = b"GIF89a\x01\x00\xff\x00\xfe\x3b"
    seen = {"cookie": None, "gif_hits": 0}
    device_holder = {}

    def login(handler):
        port = device_holder["device"].port
        handler.send_response(302)
        handler.send_header(
            "Set-Cookie",
            "SessionID=router-auth-99; Domain=127.0.0.1; Secure; SameSite=None",
        )
        handler.send_header("Location", f"https://127.0.0.1:{port}/html/main.html")
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    def main_html(handler):
        seen["cookie"] = handler.headers.get("Cookie")
        port = device_holder["device"].port
        body = (
            f"<script>top.location.href='https://127.0.0.1:{port}/home.asp';"
            f'var a="127.0.0.1:{port}";</script>'
        ).encode()
        handler.send_response(200)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def logo(handler):
        seen["gif_hits"] += 1
        handler.send_response(200)
        handler.send_header("Content-Length", str(len(gif_payload)))
        handler.end_headers()
        handler.wfile.write(gif_payload)

    device = MockDevice(
        make_handler(
            {
                ("GET", "/login"): login,
                ("GET", "/html/main.html"): main_html,
                ("GET", "/images/logo.gif"): logo,
            }
        ),
        tls_context=context,
    )
    device_holder["device"] = device
    try:
        with running_bridge(target=f"https://127.0.0.1:{device.port}", preset="huawei-zte") as runtime:
            response = http_request(proxy_url(runtime, "/login"))
            assert response.status == 302
            assert response.header("Location") == (
                f"http://127.0.0.1:{runtime.process.proxy_port()}/html/main.html"
            )
            set_cookie = response.header("Set-Cookie")
            assert "secure" not in set_cookie.lower()
            assert "domain=" not in set_cookie.lower()

            response = http_request(proxy_url(runtime, "/html/main.html"))
            body = response.body.decode()
            assert (
                f"http://127.0.0.1:{runtime.process.proxy_port()}/home.asp" in body
            )
            assert str(device.port) not in body
            assert "SessionID=router-auth-99" in (seen["cookie"] or "")
            assert "FirstMenu=Admin_0" in (seen["cookie"] or "")

            for _ in range(2):
                response = http_request(proxy_url(runtime, "/images/logo.gif"))
                assert response.body == gif_payload
                assert response.header("Content-Type") == "image/gif"
            assert seen["gif_hits"] == 1

            snapshot = runtime.server.snapshot()
            assert snapshot.tls.protocol == "TLS 1.0"
            assert "AES_128_CBC_SHA" in snapshot.tls.cipher_suite
    finally:
        device.close()


def test_plain_http_fallback_on_custom_port():
    def root(handler):
        body = b"plain-http-router-ok"
        handler.send_response(200)
        handler.send_header("Content-Type", "text/html")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    device = MockDevice(make_handler({("GET", "/"): root}))
    try:
        with running_bridge(target=f"127.0.0.1:{device.port}", preset="auto") as runtime:
            response = http_request(proxy_url(runtime))
            assert response.status == 200
            assert response.body == b"plain-http-router-ok"
            assert runtime.server.snapshot().tls.transport == "Plain HTTP"
    finally:
        device.close()


def test_bridge_control_api_and_session_reset():
    with running_bridge(target="192.168.1.1", preset="auto") as runtime:
        runtime.server.profile.active_jar().save_cookies_from_headers(
            ["SessionID=stuck-session; Path=/"]
        )
        response = http_request(control_url(runtime))
        document = response.body.decode()
        assert response.status == 200
        assert 'name="color-scheme" content="light dark"' in document
        assert ">Open router page</span>" in document
        assert '<summary id="language-switch"' in document
        assert 'data-language="en" aria-pressed="true"' in document
        assert '<details id="options-panel">' in document
        assert '<details id="logs-panel">' in document

        ping = http_request(control_url(runtime, "/_bridge/api/ping"))
        assert ping.header("X-Legacy-Router-Proxy") == "1"

        bad = control_post(runtime, "/_bridge/api/config", b'{"target":"bad host"}')
        assert bad.status == 400

        good = control_post(
            runtime, "/_bridge/api/config", b'{"target":"10.10.10.50:443","preset":"ilo"}'
        )
        snapshot = json.loads(good.body)
        assert snapshot["target"] == "10.10.10.50:443"
        assert snapshot["preset"] == "ilo"
        assert snapshot["maxSockets"] == 2

        arabic = http_request(control_url(runtime, "/_bridge?lang=ar"))
        assert '<html lang="ar" dir="rtl">' in arabic.body.decode()

        runtime.server.profile.active_jar().save_cookies_from_headers(
            ["iLOSession=abc; Path=/"]
        )
        before = json.loads(http_request(control_url(runtime, "/_bridge/api/state")).body)
        assert before["cookieCount"] > 0

        reset = control_post(runtime, "/_bridge/api/reset")
        assert reset.status == 200
        assert reset.header("Clear-Site-Data") == '"cookies"'
        assert "iLOSession=; Path=/; Max-Age=0" in "\n".join(
            reset.headers_all("Set-Cookie")
        )
        after = json.loads(http_request(control_url(runtime, "/_bridge/api/state")).body)
        assert after["cookieCount"] == 0


def test_reset_clears_device_profile_state():
    def login(handler):
        handler.send_response(200)
        handler.send_header("Set-Cookie", "SessionID=stuck-session; Path=/")
        handler.send_header("Content-Type", "text/html")
        handler.send_header("Content-Length", "17")
        handler.end_headers()
        handler.wfile.write(b"<html>login</html>")

    def app_js(handler):
        body = b"var app=1;"
        handler.send_response(200)
        handler.send_header("Content-Type", "application/javascript")
        handler.send_header("Cache-Control", "public, max-age=3600")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    device = MockDevice(
        make_handler({("GET", "/login"): login, ("GET", "/app.js"): app_js})
    )
    try:
        with running_bridge(target=device.url(), preset="ilo") as runtime:
            http_request(proxy_url(runtime, "/login"))
            http_request(proxy_url(runtime, "/app.js"))
            before = json.loads(
                http_request(control_url(runtime, "/_bridge/api/state")).body
            )
            assert before["cookieCount"] >= 1
            assert before["cachedAssets"] >= 1
            assert before["tls"]["transport"] == "Plain HTTP"

            reset = control_post(runtime, "/_bridge/api/reset")
            assert reset.status == 200
            assert reset.header("Clear-Site-Data") == '"cookies"'
            assert "SessionID=; Path=/; Max-Age=0" in "\n".join(
                reset.headers_all("Set-Cookie")
            )

            after = json.loads(
                http_request(control_url(runtime, "/_bridge/api/state")).body
            )
            assert after["cookieCount"] == 0
            assert after["cachedAssets"] == 0
            assert after["tls"]["transport"] == "Idle"
    finally:
        device.close()


def test_profile_switch_through_control_api():
    def device_a_handler(handler):
        if handler.path == "/login":
            handler.send_response(200)
            handler.send_header("Set-Cookie", "DeviceSession=abc; Path=/")
            handler.send_header("Content-Type", "text/html")
            handler.send_header("Content-Length", "17")
            handler.end_headers()
            handler.wfile.write(b"<html>login</html>")
        else:
            body = b"var device=1;"
            handler.send_response(200)
            handler.send_header("Content-Type", "application/javascript")
            handler.send_header("Cache-Control", "public, max-age=3600")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)

    def device_b_handler(handler):
        body = b"<html>device-b</html>"
        handler.send_response(200)
        handler.send_header("Content-Type", "text/html")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    device_a = MockDevice(make_handler({("ANY", "/login"): device_a_handler, ("ANY", "/app.js"): device_a_handler}))
    device_b = MockDevice(make_handler({("ANY", "/"): device_b_handler}))
    try:
        with running_bridge(target=device_a.url(), preset="ilo") as runtime:
            http_request(proxy_url(runtime, "/login"))
            http_request(proxy_url(runtime, "/app.js"))
            initial = json.loads(
                http_request(control_url(runtime, "/_bridge/api/state")).body
            )
            assert initial["target"] == device_a.url()
            assert initial["preset"] == "ilo"
            assert initial["maxSockets"] == 2
            assert initial["cachedAssets"] >= 1
            assert initial["cookieCount"] >= 1

            response = control_post(
                runtime,
                "/_bridge/api/config",
                json.dumps({"target": device_a.url(), "preset": "auto"}).encode(),
            )
            assert response.status == 200
            switched = json.loads(
                http_request(control_url(runtime, "/_bridge/api/state")).body
            )
            assert switched["preset"] == "auto"
            assert switched["maxSockets"] == 4
            assert switched["cachedAssets"] == 0
            assert switched["cookieCount"] >= 4

            http_request(proxy_url(runtime, "/app.js"))
            assert (
                json.loads(
                    http_request(control_url(runtime, "/_bridge/api/state")).body
                )["cachedAssets"]
                >= 1
            )
            response = control_post(
                runtime,
                "/_bridge/api/config",
                json.dumps({"target": device_b.url(), "preset": "auto"}).encode(),
            )
            assert response.status == 200
            endpoint_switched = json.loads(
                http_request(control_url(runtime, "/_bridge/api/state")).body
            )
            assert endpoint_switched["target"] == device_b.url()
            assert endpoint_switched["cachedAssets"] == 0
            assert any(
                "[TARGET]" in line and device_b.url() in line
                for line in endpoint_switched["logs"]
            )

            for target in ("bad host", f"http://127.0.0.1:{runtime.process.control_port()}"):
                response = control_post(
                    runtime,
                    "/_bridge/api/config",
                    json.dumps({"target": target, "preset": ""}).encode(),
                )
                assert response.status == 400
            still = json.loads(
                http_request(control_url(runtime, "/_bridge/api/state")).body
            )
            assert still["target"] == device_b.url()
    finally:
        device_a.close()
        device_b.close()


def test_origin_separation_csrf_and_dns_rebinding():
    with running_bridge(target="192.168.1.1") as runtime:
        proxy_port = runtime.process.proxy_port()
        control_port = runtime.process.control_port()

        redirect = http_request(
            f"http://127.0.0.1:{proxy_port}/_bridge?lang=ar"
        )
        assert redirect.status == 302
        assert redirect.header("Location") == (
            f"http://127.0.0.1:{control_port}/_bridge?lang=ar"
        )

        ping = http_request(
            f"http://localhost:{proxy_port}/_bridge/api/ping",
            headers={"Host": f"localhost:{proxy_port}"},
        )
        assert ping.status == 200
        assert ping.header("X-Legacy-Router-Proxy") == "1"
        assert ping.header("X-Legacy-Router-Requested-Port") == str(proxy_port)
        assert ping.header("X-Legacy-Router-Control-Port") == str(control_port)

        for method, path in [
            ("GET", "/_bridge/api/state"),
            ("POST", "/_bridge/api/config"),
            ("POST", "/_bridge/api/reset"),
            ("GET", "/_bridge/events"),
            ("GET", "/_bridge/assets/bridge.js"),
        ]:
            response = http_request(
                f"http://localhost:{proxy_port}{path}",
                method=method,
                headers={"Host": f"localhost:{proxy_port}"},
            )
            assert response.status == 404, (method, path)

        rebinding_cases = [
            ("evil host on proxy", f"http://127.0.0.1:{proxy_port}", f"attacker.evil.example:{proxy_port}", "/_bridge/api/ping", 404),
            ("control host on proxy", f"http://127.0.0.1:{proxy_port}", f"localhost:{control_port}", "/_bridge/api/ping", 404),
            ("evil host on control", f"http://127.0.0.1:{control_port}", f"attacker.evil.example:{control_port}", "/_bridge/api/state", 404),
            ("proxy host on control", f"http://127.0.0.1:{control_port}", f"localhost:{proxy_port}", "/_bridge/api/state", 404),
            ("uppercase localhost allowed", f"http://127.0.0.1:{control_port}", f"LOCALHOST:{control_port}", "/_bridge/api/ping", 200),
            ("IPv6 loopback allowed", f"http://127.0.0.1:{control_port}", f"[::1]:{control_port}", "/_bridge/api/ping", 200),
        ]
        for name, base, host, path, expected in rebinding_cases:
            response = http_request(base + path, headers={"Host": host})
            assert response.status == expected, name

        control_base = f"http://127.0.0.1:{control_port}"
        for endpoint in (
            "/_bridge/api/config",
            "/_bridge/api/reset",
            "/_bridge/api/detect-gateway",
            "/_bridge/api/logs/clear",
        ):
            variants = [
                ("missing origin", "", "same-origin", "application/json"),
                ("proxy origin", f"http://127.0.0.1:{proxy_port}", "same-site", "application/json"),
                ("external origin", "https://evil.example", "cross-site", "application/json"),
                ("cross-site sec-fetch-site", control_base, "cross-site", "application/json"),
                ("same-site sec-fetch-site", control_base, "same-site", "application/json"),
            ]
            for name, origin, sec_fetch_site, content_type in variants:
                headers = {
                    "Content-Type": content_type,
                    "Host": f"127.0.0.1:{control_port}",
                }
                if origin:
                    headers["Origin"] = origin
                if sec_fetch_site:
                    headers["Sec-Fetch-Site"] = sec_fetch_site
                response = http_request(
                    control_base + endpoint,
                    method="POST",
                    headers=headers,
                    body=b'{"target":"192.168.1.2"}',
                )
                assert response.status == 403, (endpoint, name)

        plain = http_request(
            control_base + "/_bridge/api/config",
            method="POST",
            headers={
                "Origin": control_base,
                "Sec-Fetch-Site": "same-origin",
                "Content-Type": "text/plain",
            },
            body=b'{"target":"192.168.1.2"}',
        )
        assert plain.status == 415

        for self_target in (
            f"127.0.0.1:{proxy_port}",
            f"localhost:{control_port}",
            f"[::1]:{proxy_port}",
            f"0.0.0.0:{control_port}",
        ):
            response = control_post(
                runtime,
                "/_bridge/api/config",
                json.dumps({"target": self_target}).encode(),
            )
            assert response.status == 400, self_target
            assert b"address_self_blocked" in response.body, self_target


def test_static_cache_safety_and_invalidation():
    mode = {"value": "no-store"}
    hits = {"count": 0}

    def handler(request_handler):
        hits["count"] += 1
        current = mode["value"]
        request_handler.send_response(200)
        if current == "no-store":
            request_handler.send_header("Cache-Control", "no-store")
        elif current == "private":
            request_handler.send_header("Cache-Control", "private, max-age=60")
        elif current == "pragma":
            request_handler.send_header("Pragma", "no-cache")
        elif current == "set-cookie":
            request_handler.send_header("Set-Cookie", "Tok=1")
        body = f"var hit={hits['count']};".encode()
        request_handler.send_header("Content-Type", "application/javascript")
        request_handler.send_header("Content-Length", str(len(body)))
        request_handler.end_headers()
        request_handler.wfile.write(body)

    device = MockDevice(make_handler({("GET", "/app.js"): handler, ("GET", "/auth.js"): handler, ("GET", "/cached.js"): handler, ("GET", "/cached2.js"): handler}))
    try:
        with running_bridge(target=device.url()) as runtime:
            for current in ("no-store", "private", "pragma", "set-cookie"):
                mode["value"] = current
                before = hits["count"]
                for _ in range(2):
                    response = http_request(proxy_url(runtime, "/app.js"))
                    assert "public, max-age=3600" not in response.header("Cache-Control")
                assert hits["count"] - before == 2, current

            mode["value"] = "cacheable"
            before_auth = hits["count"]
            for _ in range(2):
                http_request(
                    proxy_url(runtime, "/auth.js"),
                    headers={"Authorization": "Basic YWRtaW46c2VjcmV0"},
                )
            assert hits["count"] - before_auth == 2

            http_request(proxy_url(runtime, "/cached.js"))
            assert runtime.server.snapshot().cached_assets == 1
            runtime.server.update_target(device.url(), "ilo")
            assert runtime.server.snapshot().cached_assets == 0

            http_request(proxy_url(runtime, "/cached.js"))
            assert runtime.server.snapshot().cached_assets == 1
            endpoint = runtime.server.snapshot().resolved_target
            host = endpoint.split("://", 1)[1]
            runtime.server.update_target(f"https://{host}", "")
            assert runtime.server.snapshot().cached_assets == 0

            runtime.server.update_target(device.url(), "")
            http_request(proxy_url(runtime, "/cached2.js"))
            assert runtime.server.snapshot().cached_assets == 1
            import socket as socket_module

            probe = socket_module.socket()
            probe.bind(("127.0.0.1", 0))
            alternative_port = probe.getsockname()[1]
            probe.close()
            runtime.server.update_target(
                f"http://127.0.0.1:{alternative_port}", ""
            )
            assert runtime.server.snapshot().cached_assets == 0
    finally:
        device.close()


def test_query_redaction_in_logs_and_host_boundary_rewrite():
    def redirect(handler):
        handler.send_response(302)
        handler.send_header(
            "Location", f"http://127.0.0.1:{handler.server.server_address[1]}/done?session=supersecret"
        )
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    device = MockDevice(make_handler({("GET", "/login"): redirect}))
    try:
        with running_bridge(target=device.url()) as runtime:
            response = http_request(proxy_url(runtime, "/login?password=topsecretvalue"))
            assert response.status == 302
            logs = "\n".join(runtime.server.snapshot().logs)
            assert "topsecretvalue" not in logs
            assert "supersecret" not in logs
            assert "[GET] /login?<redacted>" in logs
            assert "[FWD] -> " in logs
            assert "[REDIRECT] " in logs
    finally:
        device.close()


def test_desktop_pages_use_browser_language():
    import socket

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    dead_port = probe.getsockname()[1]
    probe.close()

    with running_bridge(target=f"http://127.0.0.1:{dead_port}") as runtime:
        proxy_port = runtime.process.proxy_port()
        control_port = runtime.process.control_port()
        arabic_headers = {"Accept-Language": "ar-EG,en;q=0.8"}

        response = http_request(
            f"http://localhost:{control_port}/_bridge", headers=arabic_headers
        )
        document = response.body.decode()
        assert response.status == 200
        assert '<html lang="ar" dir="rtl">' in document
        assert 'data-language="ar" aria-pressed="true"' in document
        assert "فتح صفحة الراوتر" in document

        response = http_request(
            f"http://127.0.0.1:{proxy_port}/", headers=arabic_headers
        )
        document = response.body.decode()
        assert response.status == 502
        assert '<html lang="ar" dir="rtl">' in document
        assert "تعذّر فتح صفحة الجهاز" in document
        assert (
            f'href="http://127.0.0.1:{control_port}/_bridge?edit=1&amp;lang=ar"'
            in document
        )
        assert response.header("Cache-Control") == "no-store"


def test_abrupt_tls_close_without_close_notify(tmp_path, cert_pair):
    import socket

    from devices.profiles import find_preset
    from transport.client import UpstreamClient
    from transport.http_wire import UpstreamRequest

    cert_path, key_path = cert_pair
    server_ctx = server_context(
        cert_path,
        key_path,
        ssl.TLSVersion.TLSv1,
        ssl.TLSVersion.TLSv1_2,
        "ALL:@SECLEVEL=0",
    )
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    port = listener.getsockname()[1]

    def serve():
        while True:
            try:
                raw, _ = listener.accept()
            except OSError:
                return
            try:
                tls = server_ctx.wrap_socket(raw, server_side=True)
                tls.recv(8192)
                tls.sendall(
                    b"HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\nabrupt-eof-payload"
                )
                raw.close()  # no TLS close_notify
                tls.close()
            except OSError:
                pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        client = UpstreamClient(4, None)
        response, _ = client.send_request(
            f"https://127.0.0.1:{port}",
            find_preset("auto"),
            UpstreamRequest(method="GET", path="/"),
            "",
        )
        assert response.body == b"abrupt-eof-payload"
    finally:
        listener.close()
