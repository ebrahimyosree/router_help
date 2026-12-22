"""Default LAN gateway detection.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import struct
import subprocess
import sys
from pathlib import Path

DEFAULT_GATEWAY = "192.168.1.1"

_IPCONFIG_GATEWAY_RE = re.compile(
    r"(?i)Default Gateway[^:\r\n]*:\s*(\d{1,3}(?:\.\d{1,3}){3})"
)
_MAC_GATEWAY_RE = re.compile(
    r"(?m)^\s*gateway:\s*(\d{1,3}(?:\.\d{1,3}){3})\s*$"
)


def _parse_ipv4(value: str):
    try:
        return ipaddress.IPv4Address(value)
    except (ipaddress.AddressValueError, ValueError):
        return None


def _run(command: list[str], timeout: float = 2.0) -> str:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=timeout,
            check=False,
            **kwargs,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.decode("utf-8", "replace")


def detect_default_gateway() -> str:
    if sys.platform == "win32":
        output = _run(["route", "print", "0.0.0.0"])
        if output:
            gateway = parse_windows_route_print(output)
            if gateway:
                return gateway
        output = _run(["ipconfig"])
        if output:
            gateway = parse_windows_ipconfig(output)
            if gateway:
                return gateway
    elif sys.platform.startswith("linux"):
        try:
            content = Path("/proc/net/route").read_text(encoding="utf-8", errors="replace")
        except OSError:
            content = ""
        if content:
            gateway = parse_proc_net_route(content)
            if gateway:
                return gateway
        output = _run(["ip", "route", "show", "default"])
        if output:
            gateway = parse_linux_ip_route(output)
            if gateway:
                return gateway
    elif sys.platform == "darwin":
        output = _run(["route", "-n", "get", "default"])
        if output:
            gateway = parse_mac_route_get(output)
            if gateway:
                return gateway
    return DEFAULT_GATEWAY


def parse_windows_route_print(output: str) -> str:
    best_gateway = ""
    best_metric = (1 << 31) - 1
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        if fields[0] != "0.0.0.0" or fields[1] != "0.0.0.0":
            continue
        gateway = _parse_ipv4(fields[2])
        if gateway is None or gateway.is_unspecified:
            continue
        try:
            metric = int(fields[4])
        except ValueError:
            metric = best_metric - 1
        if not best_gateway or metric < best_metric:
            best_gateway = str(gateway)
            best_metric = metric
    return best_gateway


def parse_windows_ipconfig(output: str) -> str:
    for match in _IPCONFIG_GATEWAY_RE.findall(output):
        gateway = _parse_ipv4(match)
        if gateway is not None and not gateway.is_unspecified:
            return str(gateway)
    return ""


def parse_proc_net_route(content: str) -> str:
    best_gateway = ""
    best_metric = (1 << 31) - 1
    for line in content.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 8:
            continue
        if fields[1] != "00000000" or fields[7] != "00000000":
            continue
        try:
            value = int(fields[2], 16)
        except ValueError:
            continue
        if value == 0:
            continue
        packed = struct.pack("=I", value & 0xFFFFFFFF)
        address = socket.inet_ntoa(packed)
        try:
            metric = int(fields[6])
        except ValueError:
            metric = best_metric - 1
        if not best_gateway or metric < best_metric:
            best_gateway = address
            best_metric = metric
    return best_gateway


def parse_linux_ip_route(output: str) -> str:
    fields = output.split()
    for index in range(len(fields) - 1):
        if fields[index] == "via":
            gateway = _parse_ipv4(fields[index + 1])
            if gateway is not None and not gateway.is_unspecified:
                return str(gateway)
    return ""


def parse_mac_route_get(output: str) -> str:
    match = _MAC_GATEWAY_RE.search(output)
    if not match:
        return ""
    gateway = _parse_ipv4(match.group(1))
    if gateway is not None and not gateway.is_unspecified:
        return str(gateway)
    return ""
