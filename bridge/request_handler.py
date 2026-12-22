"""Device-plane request forwarding pipeline.
"""

from __future__ import annotations

from bridge.http_support import Request, ResponseWriter, group_headers
from bridge.response_handler import write_proxy_error
from bridge.security import canonical_loopback_host
from bridge.transformer import (
    get_accurate_mime_type,
    is_static_asset,
    is_transformable_text,
    rewrite_redirect_location,
    rewrite_response_text,
)
from devices.models import redact_query
from devices.registry import CachedAsset
from sessions.cookies import clean_set_cookie_header
from transport.http_wire import UpstreamRequest

MAX_CACHED_ASSET_BYTES = 512 * 1024

STRIPPED_RESPONSE_HEADERS = frozenset(
    {
        "content-length",
        "content-encoding",
        "set-cookie",
        "transfer-encoding",
        "connection",
        "keep-alive",
        "x-frame-options",
        "content-security-policy",
        "content-security-policy-report-only",
        "x-content-security-policy",
        "x-webkit-csp",
        "cross-origin-embedder-policy",
        "cross-origin-opener-policy",
        "cross-origin-resource-policy",
        "x-content-type-options",
        "strict-transport-security",
    }
)

STATIC_CACHE_STRIPPED_HEADERS = frozenset({"cache-control", "pragma", "expires"})


def handle_proxy(
    server, request: Request, writer: ResponseWriter
) -> None:
    forward = server.profile.forward_state()
    proxy_port = server.proxy_port()
    control_port = server.control_port()

    target_path = request.raw_path or "/"
    effective_proxy_host = canonical_loopback_host(request.host)

    has_authorization = bool((request.headers.get("Authorization") or "").strip())
    is_static = request.method.upper() == "GET" and is_static_asset(target_path)
    can_use_static_cache = is_static and not has_authorization
    cache_key = f"{forward.target}|{effective_proxy_host}|{target_path}"

    if can_use_static_cache:
        cached = server.profile.cached_asset(cache_key)
        if cached is not None:
            server.append_log(
                f"[CACHE] {redact_query(request.path)} ({len(cached.body)}B)"
            )
            writer.set_header("Content-Type", cached.mime_type)
            writer.set_header("Content-Length", str(len(cached.body)))
            writer.set_header("Cache-Control", "public, max-age=3600")
            writer.set_header("X-Legacy-Router-Proxy", "1")
            writer.write_header(200)
            if request.method.upper() != "HEAD":
                writer.write(cached.body)
            return

    safe_path = redact_query(target_path)
    server.append_log(f"[{request.method}] {safe_path}")

    jar = server.profile.active_jar()
    merged_cookies = jar.get_merged_cookie_header(request.headers.get("Cookie") or "")

    server.append_log(f"[FWD] -> {redact_query(forward.target)}{safe_path}")
    try:
        response, used_endpoint = server.profile.send_request(
            UpstreamRequest(
                method=request.method,
                path=target_path,
                headers=request.headers.copy(),
                body=request.body,
            ),
            merged_cookies,
        )
    except Exception as exc:  # noqa: BLE001 - any upstream failure becomes the 502 page
        server.append_log(f"[ERR] Router connection failed: {exc}")
        write_proxy_error(
            request,
            writer,
            forward.target,
            str(exc),
            proxy_port,
            control_port,
            effective_proxy_host,
        )
        return

    set_cookies = response.headers.get_all("Set-Cookie")
    if jar.save_cookies_from_headers(set_cookies):
        server.append_log("[COOKIE] Session saved")

    computed_mime = get_accurate_mime_type(
        target_path, response.headers, response.body
    )
    final_bytes = response.body
    if (
        is_transformable_text(target_path, computed_mime, response.body)
        and len(response.body) > 0
    ):
        final_bytes = rewrite_response_text(
            response.body, used_endpoint.host, proxy_port, effective_proxy_host
        )

    upstream_cc = ",".join(response.headers.get_all("Cache-Control")).lower()
    upstream_pragma = ",".join(response.headers.get_all("Pragma")).lower()
    upstream_no_cache = (
        "no-store" in upstream_cc
        or "no-cache" in upstream_cc
        or "private" in upstream_cc
        or "no-cache" in upstream_pragma
    )

    cacheable_static = (
        can_use_static_cache
        and response.status_code == 200
        and len(set_cookies) == 0
        and not upstream_no_cache
    )

    if (
        cacheable_static
        and len(final_bytes) > 0
        and len(final_bytes) <= MAX_CACHED_ASSET_BYTES
    ):
        server.profile.cache_asset(
            cache_key, CachedAsset(mime_type=computed_mime, body=final_bytes)
        )

    for header_name, values in group_headers(response.headers):
        lower = header_name.lower()
        if lower == "location":
            location = values[0] if values else ""
            rewritten = rewrite_redirect_location(
                location,
                used_endpoint.host,
                proxy_port,
                effective_proxy_host,
                forward.preset.rewrite_single_label_host,
            )
            writer.set_header("Location", rewritten)
            server.append_log(
                f"[REDIRECT] {redact_query(location)} -> {redact_query(rewritten)}"
            )
            continue
        if lower in STRIPPED_RESPONSE_HEADERS or (
            cacheable_static and lower in STATIC_CACHE_STRIPPED_HEADERS
        ):
            continue
        if lower == "content-type":
            continue
        for value in values:
            writer.add_header(header_name, value)

    for raw_cookie in set_cookies:
        cleaned = clean_set_cookie_header(raw_cookie)
        if cleaned:
            writer.add_header("Set-Cookie", cleaned)

    if cacheable_static:
        writer.set_header("Cache-Control", "public, max-age=3600")

    writer.set_header("Content-Type", computed_mime)
    writer.set_header("Content-Length", str(len(final_bytes)))
    writer.set_header("X-Legacy-Router-Proxy", "1")

    server.append_log(f"[{response.status_code}] {computed_mime}")
    writer.write_header(response.status_code)
    if request.method.upper() != "HEAD" and final_bytes:
        writer.write(final_bytes)
