"""Shared fixtures: mock legacy devices, TLS certificates and a live bridge."""

from __future__ import annotations

import contextlib
import datetime
import http.client
import http.server
import ipaddress
import socket
import ssl
import threading
import urllib.parse

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from bridge.lifecycle import BridgeRuntime, RuntimeOptions
from transport.legacy_tls import build_legacy_ssl_context


# --------------------------------------------------------------------------
# Certificates
# --------------------------------------------------------------------------
def make_certificate(tmp_path, key_size=2048, signature_hash=None, serial=1):
    key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    subject = issuer = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")]
    )
    now = datetime.datetime.now(datetime.UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(serial)
        .not_valid_before(now - datetime.timedelta(hours=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
    )
    certificate = builder.sign(
        key, signature_hash or hashes.SHA256()
    )
    cert_path = tmp_path / f"cert-{serial}.pem"
    key_path = tmp_path / f"key-{serial}.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return str(cert_path), str(key_path)


def make_certificate_openssl(tmp_path, digest="sha1", key_size=2048):
    """Generate a legacy certificate with the OpenSSL CLI (modern cryptography
    refuses SHA-1 signing). Returns (None, None) when openssl is unavailable."""
    import shutil
    import subprocess

    openssl = shutil.which("openssl")
    if openssl is None:
        return None, None
    cert_path = tmp_path / f"ossl-cert-{digest}.pem"
    key_path = tmp_path / f"ossl-key-{digest}.pem"
    command = [
        openssl,
        "req",
        "-x509",
        "-newkey",
        f"rsa:{key_size}",
        f"-{digest}",
        "-keyout",
        str(key_path),
        "-out",
        str(cert_path),
        "-days",
        "1",
        "-nodes",
        "-subj",
        "/CN=127.0.0.1",
        "-addext",
        "subjectAltName=IP:127.0.0.1",
    ]
    result = subprocess.run(command, capture_output=True, timeout=60, check=False)
    if result.returncode != 0:
        return None, None
    return str(cert_path), str(key_path)


def server_context(cert_path, key_path, min_version, max_version, ciphers):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    if ciphers:
        # Lower the security level before loading a 1024-bit key.
        context.set_ciphers(ciphers)
    context.load_cert_chain(cert_path, key_path)
    context.minimum_version = min_version
    context.maximum_version = max_version
    return context


# --------------------------------------------------------------------------
# Mock devices
# --------------------------------------------------------------------------
class MockDevice:
    """Threaded HTTP(S) server standing in for legacy router hardware."""

    def __init__(self, handler_class, tls_context=None):
        self.httpd = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), handler_class
        )
        self.httpd.daemon_threads = True
        if tls_context is not None:
            self.httpd.socket = tls_context.wrap_socket(
                self.httpd.socket, server_side=True
            )
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True
        )
        self.thread.start()

    def url(self):
        scheme = "https" if isinstance(
            getattr(self.httpd.socket, "context", None), ssl.SSLContext
        ) else "http"
        return f"{scheme}://127.0.0.1:{self.port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def make_handler(routes):
    """routes: dict[(method, path)] -> callable(handler)."""

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_HEAD(self):
            self._route("HEAD")

        def _route(self, method):
            path = urllib.parse.urlsplit(self.path).path
            callback = routes.get((method, path)) or routes.get(("ANY", path))
            if callback is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            try:
                callback(self)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    return Handler


# --------------------------------------------------------------------------
# Bridge runtime
# --------------------------------------------------------------------------
def free_port() -> int:
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
    finally:
        sock.close()


@contextlib.contextmanager
def running_bridge(target="192.168.1.1", preset="auto", port=None):
    runtime = BridgeRuntime(
        RuntimeOptions(
            port=port or free_port(),
            target=target,
            preset=preset,
            startup_timeout=0.0,
            register_gui_opener=True,
        )
    )
    assert runtime.start()
    try:
        yield runtime
    finally:
        runtime.shutdown()


class SimpleResponse:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def header(self, name, default=""):
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return default

    def headers_all(self, name):
        return [value for key, value in self.headers if key.lower() == name.lower()]


def http_request(url, method="GET", headers=None, body=None, timeout=15):
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname
    port = parsed.port or 80
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        return SimpleResponse(response.status, response.getheaders(), data)
    finally:
        connection.close()


@pytest.fixture
def cert_pair(tmp_path):
    return make_certificate(tmp_path)


@pytest.fixture
def legacy_client_context():
    return build_legacy_ssl_context(prefer_legacy=True)
