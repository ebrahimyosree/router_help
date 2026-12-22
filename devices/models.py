"""Endpoint model and target validation.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

DEFAULT_TARGET_HOST = "192.168.1.1"


@dataclass(frozen=True)
class Endpoint:
    """A resolved upstream router or legacy hardware target."""

    host: str
    port: int
    use_tls: bool
    explicit_port_or_scheme: bool

    @property
    def scheme(self) -> str:
        return "https" if self.use_tls else "http"

    @property
    def authority(self) -> str:
        is_default_port = (self.use_tls and self.port == 443) or (
            not self.use_tls and self.port == 80
        )
        if is_default_port:
            return self.host
        return f"{self.host}:{self.port}"

    @property
    def dial_address(self) -> tuple[str, int]:
        return (self.bare_host, self.port)

    @property
    def bare_host(self) -> str:
        host = self.host
        host = host.removeprefix("[")
        host = host.removesuffix("]")
        return host

    @property
    def url(self) -> str:
        return f"{self.scheme}://{self.authority}"


def _parse_valid_port(value: str) -> int | None:
    if not value:
        return None
    if not value.isdigit() or not all("0" <= ch <= "9" for ch in value):
        return None
    port = int(value)
    if port < 1 or port > 65535:
        return None
    return port


def _parse_ip(value: str):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def parse_endpoint(raw: str) -> Endpoint:
    """Parse user-supplied router input into an :class:`Endpoint`.

    When neither a port nor a scheme is provided it defaults to HTTPS on port
    443 (with the runtime HTTP :80 fallback).
    """
    trimmed = (raw or "").strip()
    lower = trimmed.lower()

    has_http = lower.startswith("http://")
    has_https = lower.startswith("https://")

    cleaned = trimmed
    if has_http:
        cleaned = cleaned[len("http://") :]
    elif has_https:
        cleaned = cleaned[len("https://") :]

    slash = cleaned.find("/")
    if slash >= 0:
        cleaned = cleaned[:slash]
    cleaned = cleaned.strip()

    host = cleaned
    parsed_port = 0
    has_port = False

    if cleaned.startswith("["):
        close = cleaned.find("]")
        if close > 0:
            host = cleaned[: close + 1]
            after = cleaned[close + 1 :]
            if after.startswith(":"):
                port = _parse_valid_port(after[1:])
                if port is not None:
                    parsed_port = port
                    has_port = True
    elif cleaned.count(":") == 1:
        colon = cleaned.rfind(":")
        port = _parse_valid_port(cleaned[colon + 1 :])
        if port is not None:
            host = cleaned[:colon].strip()
            parsed_port = port
            has_port = True
    elif cleaned.count(":") > 1:
        if _parse_ip(cleaned) is not None:
            host = f"[{cleaned}]"

    if host == "":
        host = DEFAULT_TARGET_HOST

    explicit_port_or_scheme = has_http or has_https or has_port
    port = parsed_port
    if not has_port:
        port = 80 if has_http else 443

    if has_http:
        use_tls = False
    elif has_https:
        use_tls = True
    elif port == 80:
        use_tls = False
    else:
        use_tls = True

    return Endpoint(
        host=host,
        port=port,
        use_tls=use_tls,
        explicit_port_or_scheme=explicit_port_or_scheme,
    )


class TargetValidationError(ValueError):
    """Raised when a target address fails strict validation."""


def _is_digits_and_dots_only(value: str) -> bool:
    if not value:
        return False
    return all(("0" <= ch <= "9") or ch == "." for ch in value)


def _validate_host(host: str) -> None:
    ip = _parse_ip(host)
    if ip is not None and ip.version == 4:
        return
    if _is_digits_and_dots_only(host):
        raise TargetValidationError("invalid IPv4 address in target")
    if len(host) > 253:
        raise TargetValidationError("target hostname is too long")
    for label in host.split("."):
        if len(label) == 0 or len(label) > 63:
            raise TargetValidationError("invalid target hostname")
        if label[0] == "-" or label[-1] == "-":
            raise TargetValidationError("invalid target hostname")
        for ch in label:
            if not (ch.isascii() and (ch.isalnum() or ch == "-")):
                raise TargetValidationError("invalid character in target hostname")


def _validate_authority(authority: str) -> None:
    if authority.startswith("["):
        close = authority.find("]")
        if close <= 1:
            raise TargetValidationError("invalid IPv6 address in target")
        ip_str = authority[1:close]
        ip = _parse_ip(ip_str)
        if ip is None or ip.version == 4:
            raise TargetValidationError("invalid IPv6 address in target")
        after = authority[close + 1 :]
        if after != "":
            if not after.startswith(":"):
                raise TargetValidationError("invalid port in target")
            if _parse_valid_port(after[1:]) is None:
                raise TargetValidationError("invalid port in target (must be 1-65535)")
        return

    if authority.count(":") > 1:
        ip = _parse_ip(authority)
        if ip is None or ip.version == 4:
            raise TargetValidationError("invalid host or IPv6 address in target")
        return

    host = authority
    colon = authority.find(":")
    if colon >= 0:
        host = authority[:colon]
        if _parse_valid_port(authority[colon + 1 :]) is None:
            raise TargetValidationError("invalid port in target (must be 1-65535)")
    if host == "" or "[" in host or "]" in host:
        raise TargetValidationError("invalid target host")
    _validate_host(host)


def validate_target(raw: str) -> Endpoint:
    """Strictly validate user-supplied target input and return the endpoint."""
    for ch in raw or "":
        if ord(ch) < 0x20 or ord(ch) == 0x7F:
            raise TargetValidationError(
                "target endpoint cannot contain control characters"
            )

    trimmed = (raw or "").strip(" ")
    if trimmed == "":
        raise TargetValidationError("target endpoint cannot be empty")
    for ch in trimmed:
        if ch.isspace():
            raise TargetValidationError("target endpoint cannot contain whitespace")
    if any(ch in "@<>\"'\\?#" for ch in trimmed):
        raise TargetValidationError("target endpoint contains unsupported characters")

    rest = trimmed
    idx = trimmed.find("://")
    if idx >= 0:
        scheme = trimmed[:idx].lower()
        if scheme != "http" and scheme != "https":
            raise TargetValidationError("target scheme must be http:// or https://")
        rest = trimmed[idx + 3 :]

    authority = rest.split("/", 1)[0]
    if authority == "":
        raise TargetValidationError("target host cannot be empty")

    _validate_authority(authority)
    return parse_endpoint(trimmed)


def is_loopback_or_unspecified_host(host: str) -> bool:
    bare = (host or "").strip()
    bare = bare.removeprefix("[")
    bare = bare.removesuffix("]")
    bare = bare.lower()
    bare = bare.removesuffix(".")
    if bare == "localhost" or bare.endswith(".localhost"):
        return True
    ip = _parse_ip(bare)
    if ip is not None:
        return ip.is_loopback or ip.is_unspecified
    return False


def redact_query(raw: str) -> str:
    """Strip query parameters from URLs or paths for safe diagnostic logs."""
    idx = raw.find("?")
    if idx < 0:
        return raw
    return raw[:idx] + "?<redacted>"
